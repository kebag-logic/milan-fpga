#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""One pinned Yosys for rtl.yml and rtl-fast.yml: one key, one build per workflow at most, no build elsewhere.

The key is judged by what it does: a stand-in cache holds the tree one workflow saved, and a changed pin, recipe or
build script must miss it in both workflows. The netlist-level worker, the one Verilator worker that needs Yosys, is
held against the template: same steps, index and name, the tool job's tree instead of a build, and a red aggregate
when it did not succeed. ci_gate_workflows_selftest.py runs one_tool_controls() in the hosted "CI scheduling and
evidence controls" step.
"""

import copy
import hashlib
import json
import os
import re
import subprocess
import tempfile

from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch

import ci_suite_workflows

from ci_gate_workflows import FAST_TOOL_JOB, ROOT, TEMPLATES, TOOL_WORKFLOWS, YOSYS_BUILD_STEPS
from ci_gate_workflows import FAST_TOOL_RESTORE, TOOL_CHECK, tool_check
from ci_gate_workflows import gate_graph, generate, load_template, require_one_tool_key, tool_key
from ci_suite_workflows import NETLIST_CACHE, NETLIST_JOB, NETLIST_SHARD, WORKER_VARIABLE, WORKERS
from ci_suite_workflows import package_tool, settled

SOURCE_COMMIT = "86f2ddebce7e98ce7cacc27e8a5c14cb53b51b51"
UNION_STEP = "Require every case union to succeed"
#: What the netlist worker runs in place of the template's cache and build steps.
UNPACK = ["Download the pinned Yosys build", "Restore the pinned Yosys build", TOOL_CHECK]


def evaluated(workflow: dict, edited: dict[str, bytes]) -> str:
    """The tool key as the runner evaluates it, with `edited` in place of those files' contents."""
    def digest(call: re.Match) -> str:
        """`hashFiles` of plain paths; a pattern or a missing file fails here rather than hash nothing."""
        content = b"".join(edited[path] if path in edited else ROOT.joinpath(path).read_bytes()
                           for path in re.findall(r"'([^']*)'", call.group(1)))
        return hashlib.sha256(content).hexdigest()

    key = re.sub(r"\$\{\{ hashFiles\(([^)]*)\) \}\}", digest, tool_key(workflow))
    key = re.sub(r"\$\{\{ env\.(\w+) \}\}", lambda name: workflow["env"][name.group(1)], key)
    key = key.replace("${{ runner.os }}", "runner-os")
    assert "${{" not in key, key
    return key


def recipe_edit(old: str, new: str) -> Callable[[dict], None]:
    """Replace `old` in every template copy of the Yosys recipe, its cache key included."""
    def edit(template: dict) -> None:
        """Apply the edit to one template."""
        changed = 0
        for job in template["jobs"].values():
            for step in job["steps"]:
                if step.get("name") in (*YOSYS_BUILD_STEPS, NETLIST_CACHE):
                    for holder, name in ((step, "run"), (step.get("with", {}), "key")):
                        if old in str(holder.get(name, "")):
                            holder[name] = holder[name].replace(old, new)
                            changed += 1
        assert changed, old
    return edit


def cache_controls(templates: dict[str, dict]) -> None:
    """One workflow's saved tree is the other's hit; any changed build input is a miss in both."""
    def keys(edit: Callable[[dict], None] | None = None, edited: dict[str, bytes] | None = None) -> dict[str, str]:
        """Each workflow's evaluated key after one edit of its template or of a repository file."""
        result = {}
        for name in TOOL_WORKFLOWS:
            template = copy.deepcopy(templates[name])
            if edit is not None:
                edit(template)
            result[name] = evaluated(generate(name, template), edited or {})
        return result

    saved = keys()
    for first in TOOL_WORKFLOWS:
        cache = {saved[first]}
        assert all(key in cache for key in saved.values()), saved
        print("One Yosys: the tree " + first + "'s tool job saves is a hit in every workflow")
    cache = set(saved.values())
    script = "scripts/ci_install_cache.py"
    for label, edit, edited in (
            ("the pinned version", lambda template: template["env"].update(YOSYS_VERSION="v0.67"), None),
            ("the pinned source commit", recipe_edit(SOURCE_COMMIT, "0" * 40), None),
            ("a build option", recipe_edit("ENABLE_PLUGINS := 0", "ENABLE_PLUGINS := 1"), None),
            ("a build dependency", recipe_edit("pkg-config zlib1g-dev", "pkg-config"), None),
            ("the package script the build runs", None, {script: ROOT.joinpath(script).read_bytes() + b"#\n"}),
            ("the package script to an empty file", None, {script: b""})):
        changed = keys(edit, edited)
        assert len(set(changed.values())) == 1, (label, changed)
        assert not cache & set(changed.values()), (label, changed)
        print("One Yosys: a change of " + label + " misses the cache in both workflows, under one new key")

    def unrelated(template: dict) -> None:
        """A step outside the Yosys recipe."""
        next(iter(template["jobs"].values()))["steps"].append({"name": "Unrelated step", "run": "true\n"})

    assert keys(unrelated) == saved, "a workflow edit outside the recipe rebuilds Yosys"
    print("One Yosys: a workflow edit outside the recipe still hits")


def refused(label: str, words: str, action: Callable[[], object]) -> None:
    """The action must raise ValueError in the given words."""
    try:
        action()
    except ValueError as exc:
        assert words in str(exc), (label, str(exc))
        print("One Yosys refused " + label)
    else:
        raise AssertionError("one Yosys accepted " + label)


def one_key_controls(templates: dict[str, dict], generated: dict[str, dict]) -> None:
    """Two recipes, or a build in any job but the tool jobs, stop the generation of all workflows."""
    require_one_tool_key(generated)
    for name in TOOL_WORKFLOWS:
        for label, edit in (("version", lambda template: template["env"].update(YOSYS_VERSION="v0.67")),
                            ("build option", recipe_edit("ENABLE_TCL := 0", "ENABLE_TCL := 1")),
                            ("workflow variable", lambda template: template["env"].update(CXXFLAGS="-O0"))):
            template = copy.deepcopy(templates[name])
            edit(template)
            refused("another " + label + " in " + name + " alone", "more than one cache key",
                    lambda name=name, template=template: require_one_tool_key(
                        {**generated, name: generate(name, template)}))
        build = next(step for step in generated[name]["jobs"][FAST_TOOL_JOB]["steps"]
                     if step.get("name") == YOSYS_BUILD_STEPS[1])
        for job_id in generated[name]["jobs"]:
            if job_id == FAST_TOOL_JOB:
                continue
            changed = copy.deepcopy(generated)
            changed[name]["jobs"][job_id]["steps"].append(copy.deepcopy(build))
            words = "built outside its tool jobs: " + name + " " + job_id
            try:
                require_one_tool_key(changed)
            except ValueError as exc:
                assert words in str(exc), (job_id, str(exc))
            else:
                raise AssertionError("one Yosys accepted a build in " + name + " " + job_id)
        print("One Yosys refused a build in each other job of " + name)


def inventory_controls(templates: dict[str, dict], generated: dict[str, dict]) -> None:
    """A second cache, a build elsewhere, a loose restore, another version or a writer, in any job, is refused."""
    build = next(step for step in generated["rtl"]["jobs"][FAST_TOOL_JOB]["steps"]
                 if step.get("name") == YOSYS_BUILD_STEPS[1])
    moved = build["run"].replace("/tmp/yosys-src", "$RUNNER_TEMP/tool")
    key = tool_key(generated["rtl"])
    cache = {"uses": "actions/cache@v4", "with": {"path": "/opt/yosys", "key": "yosys-other"}}
    for label, words, step in (
            ("a second cache of the tree", "has another cache", {"name": "Other cache", **cache}),
            ("a restore of another key", "has another cache", {"name": "Restore the pinned Yosys build", **cache}),
            ("a restore that accepts a miss", "has another cache",
             {"name": "Restore the pinned Yosys build", **cache, "with": {"path": "/opt/yosys", "key": key}}),
            ("a build in another directory under another name", "is built outside its tool jobs",
             {"name": "Rebuild", "run": moved}),
            ("a build under the proof step's name", "is built outside its tool jobs",
             {"name": "Install the pinned Yosys and prove the version", "run": moved}),
            ("a step that writes the tree", "is written by an unknown step",
             {"name": "Touch", "run": "touch /opt/yosys/planted\n"}),
            ("a step under another version", "has its version set again",
             {"name": "Version", "env": {"YOSYS_VERSION": "v0.67"}, "run": "true\n"}),
            ("a step that exports another version", "has its version set again",
             {"name": "Version", "run": 'echo "YOSYS_VERSION=v0.67" >> "$GITHUB_ENV"\n'})):
        for name, job_id in (("rtl-fast", "split-cdc"), ("rtl", NETLIST_JOB), ("rtl", FAST_TOOL_JOB),
                             ("docs", "docs-check")):
            if job_id == FAST_TOOL_JOB and "restore" in label:
                continue
            changed = copy.deepcopy(generated)
            changed[name]["jobs"][job_id]["steps"].append(copy.deepcopy(step))
            refused(label + " in " + name + " " + job_id, words, lambda changed=changed: require_one_tool_key(changed))
    takers = [(name, job_id) for name, workflow in generated.items() for job_id, job in workflow["jobs"].items()
              if any(step.get("name") in (FAST_TOOL_RESTORE, YOSYS_BUILD_STEPS[1]) for step in job["steps"])]
    assert sorted(takers) == sorted([
        *(("rtl", job_id) for job_id in (FAST_TOOL_JOB, NETLIST_JOB, "yosys-shards")),
        *(("rtl-fast", job_id) for job_id in (FAST_TOOL_JOB, "yosys-elaboration", "publication-census-legs",
                                              "split-cdc"))]), takers
    for name, job_id in takers:
        changed = copy.deepcopy(generated)
        steps = changed[name]["jobs"][job_id]["steps"]
        steps.append(steps.pop([step.get("name") for step in steps].index(TOOL_CHECK)))
        refused("a tree check moved from its place in " + name + " " + job_id, "tree is not checked after",
                lambda changed=changed: require_one_tool_key(changed))
    template = copy.deepcopy(templates["rtl-fast"])
    template["jobs"]["split-cdc"]["env"] = {"YOSYS_VERSION": "v0.67"}
    refused("a job under another version", "has its version set again",
            lambda: require_one_tool_key({**generated, "rtl-fast": generate("rtl-fast", template)}))


def packaging_controls(template: dict) -> None:
    """The archive steps run before rtl's cache save, so any other step or body there is refused."""
    # Written out here, since the generator and its own check both read package_tool().
    assert [step.get("run", step.get("with")) for step in package_tool()] == [
        'tar -C /opt -czf "$RUNNER_TEMP/yosys.tar.gz" yosys\n',
        {"name": "pinned-yosys-${{ github.sha }}", "path": "${{ runner.temp }}/yosys.tar.gz",
         "if-no-files-found": "error", "retention-days": 3}], package_tool()
    print("One Yosys: the archive steps only read the tree")

    def planted(steps: list[dict]) -> None:
        """Generate rtl with these steps after the build."""
        with patch.object(ci_suite_workflows, "package_tool", side_effect=[steps, package_tool()]):
            generate("rtl", template)

    archive, upload = package_tool()
    for label, steps in (("a rewritten archive step", [{**archive, "run": "touch /opt/yosys/planted\n"}, upload]),
                         ("an added step after the build", [{"name": "Planted", "run": "true\n"}, archive, upload]),
                         ("a repeated archive step in the upload's place", [archive, archive]),
                         ("the archive steps swapped", [upload, archive])):
        refused(label, "steps after the build that its key does not bind", lambda steps=steps: planted(steps))


def tree_controls(template: dict) -> None:
    """The check step's own command, on a stand-in tree: whole passes; each missing or foreign part is red.

    Another Yosys of the pinned version always leads PATH, so a check that looked there would pass."""
    build = next(step for step in template["jobs"]["yosys-shards"]["steps"] if step.get("name") == YOSYS_BUILD_STEPS[1])
    command = tool_check(build)["run"].rstrip("\n")
    version = template["env"]["YOSYS_VERSION"]

    def program(path: Path, body: str) -> None:
        """One executable shell stand-in."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)

    def judged(edit: Callable[[Path], None]) -> subprocess.CompletedProcess:
        """The check's result on a whole tree after one edit."""
        with tempfile.TemporaryDirectory(prefix="yosys-tree-") as directory:
            tree = Path(directory) / "yosys"
            says = 'echo "Yosys ' + version.removeprefix("v") + " (git sha1 " + SOURCE_COMMIT[:9] + ', g++ 13.3.0)"\n'
            program(tree / "bin/yosys", says)
            program(tree / "bin/yosys-abc", 'echo "UC Berkeley, ABC 1.01"\n')
            (tree / "ABC_REV").write_text("5" * 40 + "\n")
            (tree / "share/yosys").mkdir(parents=True)
            for name in ("simcells.v", "simlib.v", "techmap.v"):
                (tree / "share/yosys" / name).write_text("// cell\n")
            for name in ("yosys", "yosys-abc"):
                program(Path(directory) / "path" / name, (tree / "bin" / name).read_text())
            edit(tree)
            env = {**os.environ, "TREE": str(tree), "YOSYS_VERSION": version,
                   "PATH": str(Path(directory) / "path") + ":" + os.environ["PATH"]}
            return subprocess.run(["bash", "-c", command + ' --tree "$TREE"'], cwd=ROOT, check=False, text=True,
                                  capture_output=True, env=env)

    whole = judged(lambda tree: None)
    assert whole.returncode == 0, whole.stderr
    print("One Yosys: a whole tree passes its check")
    text = 'echo "Yosys {} (git sha1 {}, g++)"\n'
    for label, words, edit in (
            ("an empty yosys-abc", "bin/yosys-abc is missing, empty",
             lambda tree: (tree / "bin/yosys-abc").write_bytes(b"")),
            ("no yosys, with another on PATH", "bin/yosys is missing, empty",
             lambda tree: (tree / "bin/yosys").unlink()),
            ("no ABC_REV", "ABC_REV does not record", lambda tree: (tree / "ABC_REV").unlink()),
            ("an empty share file", "share/yosys/techmap.v is missing",
             lambda tree: (tree / "share/yosys/techmap.v").write_bytes(b"")),
            ("another version", "is not " + version,
             lambda tree: program(tree / "bin/yosys", text.format("0.67", SOURCE_COMMIT[:9]))),
            ("another commit", "is not " + version,
             lambda tree: program(tree / "bin/yosys", text.format(version[1:], "0" * 9))),
            ("a build of the commit with local changes", "is not " + version,
             lambda tree: program(tree / "bin/yosys", text.format(version[1:], SOURCE_COMMIT[:9] + "-dirty"))),
            ("a yosys-abc that fails", "bin/yosys-abc does not answer",
             lambda tree: program(tree / "bin/yosys-abc", "exit 3\n")),
            ("share data that Yosys cannot read", "cannot read its share data",
             lambda tree: program(tree / "bin/yosys", '[ "$1" = -V ] || exit 1\n' + text.format(
                 version[1:], SOURCE_COMMIT[:9])))):
        ran = judged(edit)
        assert ran.returncode == 1 and words in ran.stderr, (label, ran.returncode, ran.stderr)
        print("One Yosys: the tree check refused " + label)


def netlist_controls(template: dict) -> None:
    """The netlist worker is the template's worker with the tool job's tree, and no matrix leg names Yosys."""
    jobs = gate_graph("rtl", template)["jobs"]
    source, matrix, netlist = template["jobs"][WORKERS], jobs[WORKERS], jobs[NETLIST_JOB]
    legs, total = matrix["strategy"]["matrix"]["shard"], matrix["strategy"]["matrix"]["total"][0]
    assert sorted([*legs, NETLIST_SHARD]) == list(range(total)), (legs, NETLIST_SHARD)
    assert netlist["name"] == source["name"].replace("${{ matrix.shard }}", str(NETLIST_SHARD)).replace(
        "${{ matrix.total }}", str(total)), netlist["name"]
    assert netlist["needs"] == ["full-ci-gate", FAST_TOOL_JOB] and netlist["if"] == source["if"], netlist["needs"]
    # The whole key set of both jobs: a limit, an `env` or a `continue-on-error` added to either is a change here.
    assert {key: value for key, value in netlist.items() if key != "steps"} == {
        "name": netlist["name"], "needs": netlist["needs"], "if": source["if"], "runs-on": source["runs-on"],
        "timeout-minutes": 45}, netlist.keys()
    assert {key: value for key, value in matrix.items() if key != "steps"} == {
        "name": source["name"], "needs": source["needs"], "if": source["if"], "runs-on": source["runs-on"],
        "timeout-minutes": "${{ matrix.shard == " + str(total - 1) + " && 60 || 45 }}", "strategy": matrix["strategy"],
        "env": {WORKER_VARIABLE: template["env"][WORKER_VARIABLE]}}, matrix.keys()
    own = "${{ matrix.shard == " + str(NETLIST_SHARD) + " }}"
    expected, common = [], []
    for step in source["steps"]:
        name, condition = step.get("name"), str(step.get("if", ""))
        if name == NETLIST_CACHE:
            expected.extend(UNPACK)
        elif name != YOSYS_BUILD_STEPS[1] and ("matrix.shard" not in condition or condition == own):
            expected.append(name)
        if own.strip("${} ") not in condition:
            common.append(name)
    assert [step.get("name") for step in netlist["steps"]] == expected, expected
    assert [step.get("name") for step in matrix["steps"]] == common, common
    assert all("osys" not in json.dumps(step) for step in matrix["steps"]), "a matrix leg still names Yosys"
    # Each step whole: a shared one is the matrix's own, a netlist one the template's, with the index written out.
    whole = {step.get("name"): step for step in (*source["steps"], *matrix["steps"])}
    for step in netlist["steps"]:
        if step.get("name") not in UNPACK:
            assert step == settled(whole[step.get("name")], NETLIST_SHARD, total), step
    print(f"One Yosys: worker {NETLIST_SHARD}/{total} waits for the tool job; the other {len(legs)} do not, and "
          "neither builds Yosys")

    aggregate = jobs["verilator-suites"]
    judge, = (step for step in aggregate["steps"] if step.get("name") == UNION_STEP)
    readers = ["verilator-suites", *(job_id for job_id in jobs if job_id.startswith("union-"))]
    assert all(NETLIST_JOB in jobs[job_id]["needs"] and WORKERS in jobs[job_id]["needs"] for job_id in readers), readers
    for result, accepted in (("success", True), ("failure", False), ("skipped", False), ("cancelled", False)):
        needs = {job_id: {"result": "success"} for job_id in aggregate["needs"]} | {NETLIST_JOB: {"result": result}}
        ran = subprocess.run(["bash", "-eo", "pipefail", "-c", judge["run"]], capture_output=True, text=True,
                             env={**os.environ, "UNION_NEEDS": json.dumps(needs)}, check=False)
        assert (ran.returncode == 0) == accepted, (result, ran.stderr)
        print("One Yosys: a netlist worker that ended " + result + (" passes" if accepted else " fails")
              + " verilator-suites")


def netlist_refusals(template: dict) -> None:
    """A template the derivation cannot split faithfully is refused."""
    def step(changed: dict, name: str) -> dict:
        """One worker step of the template."""
        return next(step for step in changed["jobs"][WORKERS]["steps"] if step.get("name") == name)

    build = YOSYS_BUILD_STEPS[1]
    for label, words, edit in (
            ("a worker recipe other than the synthesis workers'", "its Yosys recipe is not yosys-shards'",
             lambda changed: step(changed, build).update(run="true\n")),
            ("a worker cache key other than the synthesis workers'", "its Yosys recipe is not yosys-shards'",
             lambda changed: step(changed, NETLIST_CACHE)["with"].update(key="yosys")),
            ("a worker without its build step", "its Yosys recipe is not yosys-shards'",
             lambda changed: changed["jobs"][WORKERS]["steps"].remove(step(changed, build))),
            ("a step for two workers", "names more than one worker",
             lambda changed: step(changed, build).update({"if": "${{ matrix.shard == 3 || matrix.shard == 4 }}"})),
            (WORKER_VARIABLE + " read by another job", "is read outside " + WORKERS,
             lambda changed: changed["jobs"]["yosys-shards"]["steps"].append(
                 {"name": "Planted reader", "run": 'echo "$' + WORKER_VARIABLE + '"\n'}))):
        changed = copy.deepcopy(template)
        edit(changed)
        refused("a template with " + label, words, lambda changed=changed: generate("rtl", changed))


def one_tool_controls() -> None:
    """Every control of the shared Yosys, on the shipped templates."""
    templates = {name: load_template(ROOT, name) for name in TEMPLATES}
    generated = {name: generate(name, template) for name, template in templates.items()}
    cache_controls(templates)
    one_key_controls(templates, generated)
    inventory_controls(templates, generated)
    packaging_controls(templates["rtl"])
    tree_controls(templates["rtl"])
    netlist_controls(templates["rtl"])
    netlist_refusals(templates["rtl"])
    print("One Yosys: one key for " + " and ".join(TOOL_WORKFLOWS) + ", bound to its pin and recipe PASS")


if __name__ == "__main__":
    one_tool_controls()
