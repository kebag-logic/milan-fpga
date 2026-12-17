#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Run every job that installs a tool in the pinned CI tools image, with its tools verified instead.

The templates and the passes before this one state what each job installs. This last pass moves such a job into
the image `ci/image/image.lock.json` names by digest, removes its installation, build and tool-cache steps, and
verifies the same tools in their place. Nothing is mapped by name alone: each removed request must be in the
image's source lock at the version the workflow pins. An installation this pass cannot map refuses generation,
so no job can install in the image, and no request can be dropped unseen.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
import re

from ci_install_requests import canonical_name, shell_installs

ROOT = Path(__file__).resolve().parents[1]
REGISTRY_IMAGE = "ghcr.io/kebag-logic/milan-ci-tools"
VERIFY_STEP = "Verify the pinned CI tools"
BUDGET_STEP = "Set CPU-derived job budgets"
RECORD_STEP = "Record actual job execution"
#: The `runner.temp` expression is the host's path, which a container job cannot read; the variable is the job's own.
HOST_TEMP, JOB_TEMP = "${{ runner.temp }}", "${{ env.CI_RUNNER_TEMP }}"

#: The shell a hosted job runs its steps with. A container job would run them with `sh`, which refuses `pipefail`.
STEP_SHELL = "bash -e {0}"

#: Steps that only cache, download or carry a tool the image holds.
CARRIED = re.compile(
    r"Cache exact (?:Python|package) downloads(?: [0-9]+)?|Resolve exact package downloads [0-9]+|"
    r"Cache the pinned (?:Markdown renderer downloads|RV32 SDK|pip downloads|Verilator build|Yosys build)|"
    r"Cache the pinned Yosys build for the netlist-level suite owner|Cache the Scala toolchain|"
    r"Cache verified sv2v archive|Cache pinned (?:evidence reader downloads|field oracle build)|"
    r"(?:Package|Upload|Download) the pinned Yosys build|Put a job-private Python environment on PATH")
#: Steps that restore a build another job made: the job needs that tool, so it is verified.
RESTORED = {"Restore the pinned Yosys build": "yosys"}
#: Steps that fetch or build one release whole. The step must name the locked archive's checksum, or take its
#: version from the workflow variable given here, which must hold the locked version.
RELEASES = {
    "Install the pinned sv2v release": ("sv2v", None),
    "Install sv2v for the netlist-level suite owner": ("sv2v", None),
    "Install sbt": ("sbt", None),
    "Build Verilator from source on cache miss": ("verilator", "VERILATOR_VERSION"),
    "Build Yosys from source on cache miss": ("yosys", "YOSYS_VERSION"),
    "Build the pinned tsn-gen field oracle on its suite owner": ("tsn-gen", "TSN_GEN_REV"),
}
#: The installing line of each step whose other lines stay: its tool, and the form that adopts the image's copy.
SDK = 'python3 scripts/ci_rv32_sdk.py --destination "$HOME/br-milan-rv32/host"'
ADOPTED = {
    SDK: ("rv32-sdk",
          "python3 scripts/ci_rv32_sdk.py --verify-only --destination /opt/rv32-sdk\n"
          'mkdir -p "$HOME/br-milan-rv32"\n'
          'ln -s /opt/rv32-sdk "$HOME/br-milan-rv32/host"\n'
          'test -x "$HOME/br-milan-rv32/host/bin/riscv32-linux-gcc"'),
    "python3 scripts/ci_litex_env.py": ("VexiiRiscv", "python3 scripts/ci_litex_env.py --check"),
}
#: A gate's own fallback for an absent tclsh: the image holds it, so its absence is a failure.
TCL_FALLBACK = ("command -v tclsh >/dev/null || {\n  sudo apt-get update -qq\n"
                "  sudo apt-get install -y --no-install-recommends tcl\n}\n")
#: Lines that only prepare an installation.
PREPARED = (": # package index prepared above", "sudo apt-get update -qq",
            "sudo ln -sf /opt/yosys/bin/yosys /opt/yosys/bin/yosys-abc /usr/local/bin/")
INSTALLS = ("python3 -m pip install ", "sudo apt-get install ", "sudo apt-get -o Dir::Cache::archives=")
#: What each step does once its installation is gone.
RENAMED = {
    "Install and verify the pinned RV32 SDK": "Verify the pinned RV32 SDK",
    "Place the VexiiRiscv source at the revision LiteX pins": "Check the VexiiRiscv source at the revision LiteX pins",
    "Install GoogleTest and GoogleMock and print the versions": "Print the GoogleTest and GoogleMock versions",
    "Install the pinned Yosys and prove the version": "Prove the pinned Yosys version",
}
#: What no step of an image job may still do.
FORBIDDEN = re.compile(r"\bsudo\b|\bapt(?:-get)?\s|\bpip3? install\b|\bcurl\s|\bwget\s|\bgit clone\b|"
                       r"ci_install_cache\.py|"
                       r"ci_litex_env\.py(?! --check)|ci_rv32_sdk\.py(?! --verify-only)")


def locked_image(root: Path = ROOT) -> str:
    """The published repository at the digest the image lock records."""
    digest = json.loads((root / "ci/image/image.lock.json").read_text())["image_digest"]
    if re.fullmatch(r"sha256:[0-9a-f]{64}", digest) is None:
        raise ValueError("ci/image/image.lock.json: no immutable image digest")
    return REGISTRY_IMAGE + "@" + digest


def source_rows(root: Path = ROOT) -> dict[str, dict]:
    """The image's locked tools, under names compared as pip compares them."""
    pins = json.loads((root / "ci/image/sources.lock.json").read_text())
    return {canonical_name(row["tool"]): row for row in pins["packages"] + pins["sources"]}


def supplied(request: dict, rows: dict[str, dict]) -> str:
    """The locked tool that answers one installation request, at the version it asks for."""
    row = rows.get(canonical_name(str(request["tool"])))
    if row is None:
        raise ValueError("the CI tools image does not hold " + str(request["tool"]))
    pin = request["pin"]
    if pin is not None and str(pin).removeprefix("v") != str(row["version"]).removeprefix("v"):
        raise ValueError(f"the CI tools image holds {request['tool']} {row['version']}, not {pin}")
    return str(request["tool"])


def logical_lines(body: str) -> list[str]:
    """Physical lines joined while a trailing backslash continues them."""
    lines: list[str] = []
    for line in body.splitlines():
        if lines and lines[-1].endswith("\\"):
            lines[-1] += "\n" + line
        else:
            lines.append(line)
    return lines


def release(step: dict, env: dict, rows: dict[str, dict]) -> str:
    """The tool a whole-step release installation supplies, held to the locked archive or version."""
    tool, variable = RELEASES[step["name"]]
    row = rows[tool]
    held = row["sha256"] in step["run"] if variable is None else (
        "$" + variable in step["run"] and env.get(variable) == row["version"])
    if not held:
        raise ValueError(f"{step['name']}: the CI tools image holds {tool} {row['version']}, not this step's release")
    return tool


def verified_body(step: dict, env: dict, rows: dict[str, dict]) -> tuple[str, list[str]]:
    """A step's body with its installation removed or replaced, and the tools that installation requested."""
    body, tools = step["run"], []
    if TCL_FALLBACK in body:
        body = body.replace(TCL_FALLBACK, "command -v tclsh >/dev/null\n")
        tools.append("tcl")
    kept = []
    for line in logical_lines(body):
        if line.startswith(INSTALLS):
            # The inventory's reader takes the runner's directory in the spelling its walker resolves it to.
            line = line.replace("$RUNNER_TEMP", "${RUNNER_TEMP}")
            tools += [supplied(request, rows) for request in shell_installs(line, env, ROOT)]
        elif line in ADOPTED:
            tool, form = ADOPTED[line]
            tools.append(tool)
            kept.append(form)
        elif line not in PREPARED:
            kept.append(line)
    if kept == body.splitlines() and not tools:
        return step["run"], []
    if [line for line in kept if line.strip() and line != "set -euo pipefail"]:
        return "\n".join(kept) + "\n", tools
    return "", tools


def job_temp(step: dict) -> dict:
    """Name the job's own temporary directory wherever an action's input names the host's."""
    if "with" not in step:
        return step
    return {**step, "with": {key: value.replace(HOST_TEMP, JOB_TEMP) if isinstance(value, str) else value
                             for key, value in step["with"].items()}}


def supply_steps(steps: list[dict], env: dict, rows: dict[str, dict]) -> tuple[list[dict], list[str]]:
    """A job's steps without its installations, and every tool they asked for, in order."""
    kept, tools = [], []
    for step in steps:
        name = step.get("name", "")
        if step.get("uses", "").startswith("actions/setup-python@"):
            if not rows["python3-12"]["version"].startswith(step["with"]["python-version"]):
                raise ValueError("the CI tools image holds another Python than the workflow selects")
            tools.append("python")
        elif name in RELEASES:
            tools.append(release(step, env, rows))
        elif name in RESTORED:
            tools.append(RESTORED[name])
        elif CARRIED.fullmatch(name) is None:
            step = copy.deepcopy(step)
            if "run" in step:
                body, requested = verified_body(step, env, rows)
                tools += requested
                if not body:
                    continue
                if body != step["run"]:
                    step["run"], step["name"] = body, RENAMED.get(name, name)
            kept.append(step)
    return kept, list(dict.fromkeys(tools))


def check_supplied(job_id: str, job: dict, dropped: set[str]) -> None:
    """An image job may neither install nor read an output of a step this pass removed."""
    for step in job["steps"]:
        where = job_id + ": " + str(step.get("name"))
        if step.get("uses", "").startswith("actions/setup-") or FORBIDDEN.search(step.get("run", "")):
            raise ValueError(where + ": an installation the CI tools image does not supply")
        if HOST_TEMP in json.dumps(step):
            raise ValueError(where + ": names the host's temporary directory")
        for reference in re.findall(r"steps\.([\w-]+)\.", json.dumps(step)):
            if reference in dropped:
                raise ValueError(where + ": reads removed step " + reference)


def supply_job(job_id: str, job: dict, env: dict, rows: dict[str, dict], image: str) -> dict:
    """One job in the image, or the job unchanged when it installs nothing."""
    steps, tools = supply_steps(job["steps"], {**env, **job.get("env", {})}, rows)
    if steps == job["steps"]:
        return job
    if not tools:
        raise ValueError(job_id + ": its removed steps name no tool to verify")
    if "container" in job or "services" in job:
        raise ValueError(job_id + ": already runs in a container of its own")
    if "defaults" in job or any("shell" in step for step in job["steps"]):
        raise ValueError(job_id + ": selects a shell of its own")
    names = [step.get("name") for step in steps]
    steps = [job_temp(step) for step in steps]
    steps.insert(names.index(BUDGET_STEP) + 1, {
        "name": VERIFY_STEP, "id": "ci_image_tools",
        "run": ('printf \'CI_RUNNER_TEMP=%s\\n\' "$RUNNER_TEMP" >> "$GITHUB_ENV"\n'
                "python3 ci/image/verify_tools.py " + " ".join(tools) + "\n")})
    for step in steps:
        if step.get("name") == RECORD_STEP:
            step["run"] = step["run"].rstrip("\n") + " --image " + image + "\n"
    result = {}
    for key, value in job.items():
        if key == "steps":
            result.update(container=image, defaults={"run": {"shell": STEP_SHELL}})
            value = steps
        elif key == "env":
            value = {name: item for name, item in value.items() if name != "PIP_CONSTRAINT"}
            if not value:
                continue
        elif key == "permissions":
            # The package is private: a job that lists its token's scopes must also list the one that pulls it.
            value = {**value, "packages": "read"}
        result[key] = value
    kept = {step.get("id") for step in steps}
    check_supplied(job_id, result, {step["id"] for step in job["steps"] if "id" in step} - kept)
    return result


def generate(source: dict) -> dict:
    """Every installing job in the locked image; every other job unchanged."""
    rows, image = source_rows(), locked_image()
    jobs = {job_id: supply_job(job_id, job, source.get("env", {}), rows, image)
            for job_id, job in source["jobs"].items()}
    for job_id, job in jobs.items():
        if "container" not in job and any(FORBIDDEN.search(step.get("run", "")) for step in job["steps"]):
            raise ValueError(job_id + ": installs outside the CI tools image")
    return {**source, "jobs": jobs}
