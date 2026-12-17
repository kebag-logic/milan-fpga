#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Hold the CI tools image pass: what it may change in a job, and what it must refuse.

ci_gate_workflows_selftest.py runs these controls in the hosted "CI scheduling and evidence controls" step.
"""

from __future__ import annotations

from collections.abc import Callable
import copy
import json
import re

import ci_image_workflows
from ci_image_workflows import ADOPTED, HOST_TEMP, JOB_TEMP, RENAMED, VERIFY_STEP, locked_image, supply_job
from ci_gate_workflows import ROOT, TEMPLATES, derive, generate, load_template

#: Written apart from the pass's own patterns: every way a step could still bring in a tool.
INSTALLER = re.compile(r"pip install|apt-get|apt install|\bsudo\b|\bcurl\b|\bwget\b|git clone|make install|venv|"
                       r"ci_install_cache\.py|ci_rv32_sdk\.py --destination|ci_litex_env\.py(?! --check)")
TOOL_CACHE = re.compile(r"/opt/|\.cache/(?:pip|milan-|coursier)|br-milan-rv32|ci_packages_|ci-sv2v-cache|tsn-gen")


def identity(step: dict) -> str:
    """A step's identifier; the collector's steps, which leave no receipt, have only a name or an action."""
    return step.get("id") or step.get("name") or step["uses"]


def step_controls(where: str, before: dict, after: dict) -> int:
    """A kept step differs from its derivation only by removed installing lines and the documented replacements."""
    fixed = {key: value for key, value in before.items() if key not in ("name", "run", "with")}
    assert {key: value for key, value in after.items() if key not in ("name", "run", "with")} == fixed, where
    assert json.dumps(after.get("with")) == json.dumps(before.get("with")).replace(HOST_TEMP, JOB_TEMP), where
    if before.get("run") == after.get("run"):
        assert before.get("name") == after.get("name"), where
        return 0
    if before["name"] == "Record actual job execution":
        assert after["run"] == before["run"].rstrip("\n") + " --image " + locked_image() + "\n", where
        return 0
    assert after["name"] == RENAMED.get(before["name"], before["name"]), where
    original, kept = before["run"].splitlines(), after["run"].splitlines()
    added = {line for _, form in ADOPTED.values() for line in form.splitlines()} | {"command -v tclsh >/dev/null"}
    at = 0
    for line in kept:
        if line in original[at:]:
            at = original.index(line, at) + 1
        else:
            assert line in added, (where, line)
    removed = [line for line in original if line not in kept]
    assert any(INSTALLER.search(line) for line in removed), (where, removed)
    return 1


def job_controls(name: str, job_id: str, before: dict, after: dict) -> int:
    """One job keeps its gates, conditions, limits and order; only an installing job moves into the image."""
    where = name + "/" + job_id
    installs = any(INSTALLER.search(step.get("run", "")) or step.get("uses", "").startswith("actions/setup-")
                   for step in before["steps"])
    if not installs:
        assert after == before, where
        return 0
    assert after["container"] == locked_image(), where
    assert after["defaults"] == {"run": {"shell": "bash -e {0}"}}, where
    assert "PIP_CONSTRAINT" not in after.get("env", {}), where
    for key in set(before) - {"steps", "env", "permissions"}:
        assert after[key] == before[key], (where, key)
    scopes = before.get("permissions")
    assert after.get("permissions") == (None if scopes is None else {**scopes, "packages": "read"}), where
    verify, = (step for step in after["steps"] if step.get("name") == VERIFY_STEP)
    for line, (tool, _) in ADOPTED.items():
        if any(line in step.get("run", "").splitlines() for step in before["steps"]):
            assert tool in verify["run"].split(), (where, tool)
    by_id = {identity(step): step for step in before["steps"]}
    assert "if" not in verify and after["steps"].index(verify) == 2, where
    kept = [step for step in after["steps"] if step is not verify]
    names = [identity(step) for step in kept]
    assert names == [key for key in by_id if key in names], where
    changed = sum(step_controls(where + "/" + key, by_id[key], step) for key, step in zip(names, kept))
    for step in after["steps"]:
        assert INSTALLER.search(step.get("run", "")) is None, (where, identity(step))
    for step_id in set(by_id) - set(names):
        step = by_id[step_id]
        assert not step_id.startswith("gate_"), (where, step["name"])
        body = step.get("run", "") + json.dumps(step.get("with", {}))
        assert INSTALLER.search(body) or TOOL_CACHE.search(body) or "python-version" in body or (
            "yosys" in body), (where, step["name"])
    return 1 + changed


def refused(label: str, words: str, attempt: Callable[[], object]) -> None:
    """The pass must refuse, and for this control's own reason."""
    try:
        attempt()
    except ValueError as exc:
        assert words in str(exc), (label, str(exc))
        print("Image pass refused " + label + ": " + str(exc)[:150])
    else:
        raise AssertionError("image pass accepted " + label)


def refusal_controls() -> None:
    """Each planted installation the image cannot answer for stops generation."""
    rows, image = ci_image_workflows.source_rows(), locked_image()
    source = derive("rtl-fast", load_template(ROOT, "rtl-fast"))
    env = source["env"]

    def planted(job_id: str, edit: Callable[[list[dict]], None], environment: dict | None = None,
                **keys: object) -> Callable[[], object]:
        """Supply one derived job after editing its steps, its keys or the workflow environment."""
        job = copy.deepcopy(source["jobs"][job_id])
        edit(job["steps"])
        return lambda: supply_job(job_id, {**job, **keys}, {**env, **(environment or {})}, rows, image)

    def append(body: str) -> Callable[[list[dict]], None]:
        """A further step with this body."""
        return lambda steps: steps.append({"name": "Planted step", "id": "planted", "run": body})

    def keep(_: list[dict]) -> None:
        """No edit."""

    for label, words, attempt in (
            ("a package the image lacks", "does not hold numpy",
             planted("firmware-unit", append("python3 -m pip install --quiet numpy\n"))),
            ("a distribution package the image lacks", "does not hold qemu-system-arm",
             planted("firmware-unit", append("sudo apt-get install -y qemu-system-arm\n"))),
            ("another version than the image's", "holds tcl 8.6.14build1, not 8.6.0",
             planted("firmware-unit", append("sudo apt-get install -y tcl=8.6.0\n"))),
            ("an indented installation", "does not supply",
             planted("firmware-unit", append("if true; then\n  python3 -m pip install pyyaml\nfi\n"))),
            ("a download", "does not supply", planted("firmware-unit", append("curl -fsSL https://example.org/x\n"))),
            ("a clone", "does not supply", planted("firmware-unit", append("git clone https://example.org/x.git\n"))),
            ("a reworded SDK installation", "does not supply",
             planted("firmware-unit", append("python3 scripts/ci_rv32_sdk.py  --destination /tmp/sdk\n"))),
            ("a reworded CPU source placement", "does not supply",
             planted("firmware-unit", append("cd . && python3 scripts/ci_litex_env.py\n"))),
            ("a moved Verilator version", "holds verilator v5.050",
             planted("verilator-lint", keep, {"VERILATOR_VERSION": "v5.052"})),
            ("a moved Yosys version", "holds yosys v0.66", planted("split-cdc", keep, {"YOSYS_VERSION": "v0.67"})),
            ("another sv2v archive", "holds sv2v v0.0.12", planted("split-cdc", lambda steps: [
                step.update(run=step["run"].replace("ff8c9eea", "00000000")) for step in steps
                if step["name"] == "Install the pinned sv2v release"])),
            ("a step reading a removed step", "reads removed step ci_packages_2", planted(
                "firmware-unit", append('echo "${{ steps.ci_packages_2.outputs.key }}"\n'))),
            ("the host's temporary directory in a command", "names the host's temporary directory",
             planted("firmware-unit", append('ls "${{ runner.temp }}"\n'))),
            ("a job with its own container", "already runs in a container",
             planted("firmware-unit", keep, container="ubuntu:24.04")),
            ("a job with its own shell", "selects a shell of its own",
             planted("firmware-unit", keep, defaults={"run": {"shell": "sh"}})),
            ("a step with its own shell", "selects a shell of its own",
             planted("firmware-unit", lambda steps: steps[-1].update(shell="sh")))):
        refused(label, words, attempt)
    untouched = copy.deepcopy(source)
    untouched["jobs"]["rtl-fast"]["steps"].append({"name": "Planted step", "run": "if true; then curl x; fi\n"})
    refused("an installation in a job that keeps the hosted runner", "installs outside the CI tools image",
            lambda: ci_image_workflows.generate(untouched))


def main() -> int:
    """Hold every generated workflow against its derivation, then every planted refusal."""
    for name in TEMPLATES:
        template = load_template(ROOT, name)
        before, after = derive(name, template), generate(name, template)
        assert {key: value for key, value in after.items() if key != "jobs"} == {
            key: value for key, value in before.items() if key != "jobs"}, name
        assert list(after["jobs"]) == list(before["jobs"]), name
        moved = [job_controls(name, job_id, job, after["jobs"][job_id]) for job_id, job in before["jobs"].items()]
        print(f"{name}: {sum(map(bool, moved))} of {len(moved)} jobs run in the CI tools image and install nothing; "
              "every gate, condition and limit is unchanged")
    refusal_controls()
    print("CI tools image workflow controls: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
