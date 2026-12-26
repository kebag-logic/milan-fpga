#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Materialize exhaustive case workers and one executed union job per parent."""

from __future__ import annotations

import copy
import re

from ci_suite_pieces import PIECE_SECONDS
from suite_shards import PINNED_SUITES, WORKER_OVERHEAD_SECONDS

WORKERS = "verilator-shards"
#: The worker that owns the netlist-level suite, in a job of its own: it alone needs the pinned Yosys, and a
#: job's `needs` holds every leg of its matrix. In the matrix it did not wait, so it built its own Yosys
#: (9 min 40 s) whenever it started before the tool job had saved one, and the other workers need not wait.
NETLIST_JOB = "verilator-netlist-shard"
NETLIST_SHARD = PINNED_SUITES["chmap_capture"]
YOSYS_BUILD = "Build Yosys from source on cache miss"
YOSYS_CACHE = "Cache the pinned Yosys build"
NETLIST_CACHE = YOSYS_CACHE + " for the netlist-level suite owner"
YOSYS_INSTALL = "Install the pinned Yosys and prove the version"
YOSYS_UNPACK = "Restore the pinned Yosys build"
#: The one workflow variable that only the workers' tsn-gen step reads. It moves to their job, so the tool job
#: runs under the environment of rtl-fast's, and the two share one cache key with every variable still in it.
WORKER_VARIABLE = "TSN_GEN_REV"
#: Every worker's job limit in minutes but the dedicated clock leg's.
WORKER_TIMEOUT = 45


def inventory_dependencies() -> dict:
    """Inventory readers need the same pinned source lists as suite workers."""
    return {"name": "Fetch inventory dependencies",
            "run": "git submodule update --init third_party/verilog-axis protocol-processor "
                   "gptp-processor third_party/tsn-c-stack\n"}


def check_inventory_dependencies(source: dict) -> None:
    """Refuse any driver-inventory consumer without earlier pinned preparation."""
    readers = ("scripts/ci_suite_pieces.py", "scripts/ci_suite_collect.py",
               "scripts/ci_runtime_evidence.py collect", "scripts/ci_suite_pieces_selftest.py")
    preparation = inventory_dependencies()["run"].strip()
    for job_id, job in source["jobs"].items():
        prepared = False
        for step in job["steps"]:
            body = step.get("run", "")
            if body.strip() == preparation and "if" not in step and not step.get("continue-on-error"):
                prepared = True
            reads = any(reader in body for reader in readers) or (
                "scripts/run_all_suites.sh" in body and "--ci-pieces" in body)
            if reads and not prepared:
                raise ValueError(job_id + ": inventory reader lacks pinned dependency preparation")


def union_job(suite: str) -> dict:
    """Each union waits for every worker that may hold its driver-derived partitions."""
    needs = [WORKERS, NETLIST_JOB]
    return {
        "name": "Union " + suite, "needs": ["full-ci-gate", *needs],
        "if": "${{ always() && needs.full-ci-gate.outputs.run_full == 'true' }}",
        "runs-on": "ubuntu-24.04", "timeout-minutes": 2,
        "steps": [
            {"uses": "actions/checkout@v4"},
            inventory_dependencies(),
            {"name": "Download executed case evidence", "uses": "actions/download-artifact@v4",
             "with": {"pattern": "suite-logs-*", "path": "${{ runner.temp }}/piece-logs"}},
            {"name": "Require successful owners and every case exactly once",
             "env": {"CASE_NEEDS": "${{ toJSON(needs) }}"},
             "run": """python3 - <<'PY'
import json, os
needs = json.loads(os.environ['CASE_NEEDS'])
assert all(row['result'] == 'success' for row in needs.values()), needs
PY
python3 scripts/ci_suite_pieces.py union """ + suite + """ \
  --head "$GITHUB_SHA" --tree "$(git rev-parse 'HEAD^{tree}')" \
  --output "$RUNNER_TEMP/union" "$RUNNER_TEMP"/piece-logs/suite-logs-*
"""},
            {"name": "Upload verified suite union", "uses": "actions/upload-artifact@v4",
             "with": {"name": "suite-union-" + suite, "path": "${{ runner.temp }}/union",
                      "if-no-files-found": "error", "retention-days": 3}},
        ],
    }


PREFLIGHT_JOB = "verilator-preflight"
PREFLIGHT_ARTIFACT = "suite-preflight"
#: The worker setup the preflight keeps: the same checkout and SHA record. Its
#: self-tests read no submodule and need no Verilator, Yosys, sv2v or tsn-gen:
#: `--preflight-only` passes in a tree exported without submodules.
PREFLIGHT_SETUP = ("Record the tree this worker validates",)


def preflight_job(worker: dict) -> dict:
    """The sweep's preflight self-tests once per head, beside the workers, which skip them.

    Every worker ran the same eight self-tests on the same tree before its suites. This job
    runs them once, in parallel with the workers so that its own setup is not on their
    critical path, and verilator-suites requires its success and its SHA record.
    Issue #998; REQ-VER-01 and REQ-VER-04."""
    steps = [{"uses": "actions/checkout@v4"}]
    for step in worker["steps"]:
        if step.get("name") in PREFLIGHT_SETUP:
            kept = copy.deepcopy(step)
            if kept["name"] == "Record the tree this worker validates":
                if kept["run"].count("/suite-logs") != 2:
                    raise ValueError("template worker's SHA record lacks its two suite-logs paths")
                kept["run"] = kept["run"].replace("/suite-logs", "/" + PREFLIGHT_ARTIFACT)
            steps.append(kept)
    if [step.get("name") for step in steps[1:]] != list(PREFLIGHT_SETUP):
        raise ValueError("template worker lacks the preflight's setup steps")
    steps += [
        {"name": "Run the sweep's preflight self-tests once for this head",
         "run": 'scripts/run_all_suites.sh "$RUNNER_TEMP/' + PREFLIGHT_ARTIFACT + '" --preflight-only\n'},
        {"name": "Upload this head's preflight logs", "if": "${{ always() }}",
         "uses": "actions/upload-artifact@v4",
         "with": {"name": PREFLIGHT_ARTIFACT, "path": "${{ runner.temp }}/" + PREFLIGHT_ARTIFACT,
                  "if-no-files-found": "error", "retention-days": 3}},
    ]
    return {"name": "Verilator preflight", "needs": worker["needs"], "if": worker["if"],
            "runs-on": worker["runs-on"], "timeout-minutes": 15, "steps": steps}


def preflight_checks() -> list[dict]:
    """verilator-suites' binding of the preflight: its artifact for this SHA, and its success."""
    return [
        {"name": "Download this head's preflight logs", "uses": "actions/download-artifact@v4",
         "continue-on-error": True,
         "with": {"name": PREFLIGHT_ARTIFACT, "path": "${{ runner.temp }}/" + PREFLIGHT_ARTIFACT}},
        {"name": "Require the preflight to have passed for this run's SHA", "if": "${{ always() }}",
         "env": {"GATE_SHA": "${{ needs.full-ci-gate.outputs.target_sha }}",
                 "PREFLIGHT_RESULT": "${{ needs." + PREFLIGHT_JOB + ".result }}"},
         "run": """python3 scripts/ci_events.py --require-target-sha --expect 1 \\
  --sha gate="$GATE_SHA" --sha run="$GITHUB_SHA" \\
  --sha checkout="$(git rev-parse HEAD)" -- "$RUNNER_TEMP/""" + PREFLIGHT_ARTIFACT + """"
if [ "$PREFLIGHT_RESULT" != success ]; then
  echo "the Verilator preflight ended: $PREFLIGHT_RESULT; no worker ran the self-tests" >&2
  exit 1
fi
echo "verilator-suites: the preflight self-tests passed once at $GITHUB_SHA"
"""},
    ]


def package_tool() -> list[dict]:
    """The tool job's archive of the built tree for this run's workers; it only reads the tree."""
    return [{"name": "Package the pinned Yosys build",
             "run": 'tar -C /opt -czf "$RUNNER_TEMP/yosys.tar.gz" yosys\n'},
            {"name": "Upload the pinned Yosys build", "uses": "actions/upload-artifact@v4",
             "with": {"name": "pinned-yosys-${{ github.sha }}", "path": "${{ runner.temp }}/yosys.tar.gz",
                      "if-no-files-found": "error", "retention-days": 3}}]


def take_tool(worker: dict, check: dict) -> None:
    """Unpack and check the tool job's tree before the worker's version proof, and wait for that job."""
    worker["needs"] = ["full-ci-gate", "yosys-tool"]
    position = next(index for index, step in enumerate(worker["steps"]) if step.get("name") == YOSYS_INSTALL)
    worker["steps"][position:position] = [
        {"name": "Download the pinned Yosys build", "uses": "actions/download-artifact@v4",
         "with": {"name": "pinned-yosys-${{ github.sha }}", "path": "${{ runner.temp }}/yosys-tool"}},
        {"name": YOSYS_UNPACK,
         "run": 'sudo tar -C /opt -xzf "$RUNNER_TEMP/yosys-tool/yosys.tar.gz"\n'},
        copy.deepcopy(check)]


def separate_yosys_build(source: dict) -> None:
    """Build the unchanged pinned tool once before the timed synthesis workers."""
    from ci_gate_workflows import fast_tool_key, tool_check
    worker = source["jobs"]["yosys-shards"]
    build_names = {YOSYS_CACHE, YOSYS_BUILD}
    build_steps = [copy.deepcopy(step) for step in worker["steps"] if step.get("name") in build_names]
    if [step["name"] for step in build_steps] != [YOSYS_CACHE, YOSYS_BUILD]:
        raise ValueError("missing Yosys build recipe")
    build_steps[0]["with"]["key"] = fast_tool_key(build_steps[0], worker["runs-on"], "yosys-shards")
    source["jobs"]["yosys-tool"] = {
        "name": "Prepare pinned Yosys", "runs-on": worker["runs-on"], "timeout-minutes": 29,
        "needs": "full-ci-gate", "if": worker["if"],
        "steps": [{"uses": "actions/checkout@v4"}, *build_steps, tool_check(build_steps[1]), *package_tool()]}
    worker["steps"] = [step for step in worker["steps"] if step.get("name") not in build_names]
    take_tool(worker, tool_check(build_steps[1]))


def step_shard(step: dict) -> int | None:
    """The one worker whose index a step's condition names, or None for a step every worker runs."""
    found = re.findall(r"matrix\.shard == ([0-9]+)", str(step.get("if", "")))
    if len(found) > 1:
        raise ValueError(str(step.get("name")) + ": condition names more than one worker")
    return int(found[0]) if found else None


def settled(value: object, shard: int, total: int) -> object:
    """A worker's job with its matrix values written out and the condition they settle removed."""
    if isinstance(value, dict):
        return {key: settled(item, shard, total) for key, item in value.items()
                if key != "strategy" and (key, item) != ("if", "${{ matrix.shard == " + str(shard) + " }}")}
    if isinstance(value, list):
        return [settled(item, shard, total) for item in value]
    if isinstance(value, str):
        return value.replace("${{ matrix.shard }}", str(shard)).replace("${{ matrix.total }}", str(total))
    return value


def separate_netlist_shard(source: dict) -> None:
    """Move the netlist owner out of the matrix, its index, total, name and steps kept, to take the tool job's tree.

    The steps that name one worker stay only where that worker runs, so no matrix leg can build Yosys. It is a
    plain job, not a matrix of one: GitHub reports a skipped matrix by its unexpanded name, and two matrices
    under one name template could not be told apart."""
    from ci_gate_workflows import tool_check
    worker, synthesis = source["jobs"][WORKERS], source["jobs"]["yosys-shards"]
    own = [step for step in worker["steps"] if step_shard(step) == NETLIST_SHARD]
    built = [step for step in own if step.get("name") in (NETLIST_CACHE, YOSYS_BUILD)]
    recipe = [step for step in synthesis["steps"] if step.get("name") in (YOSYS_CACHE, YOSYS_BUILD)]
    if ([step.get(key) for step in built for key in ("uses", "with", "run")]
            != [step.get(key) for step in recipe for key in ("uses", "with", "run")]
            or len(built) != 2 or worker["runs-on"] != synthesis["runs-on"]):
        raise ValueError(WORKERS + ": its Yosys recipe is not yosys-shards'")
    matrix = worker["strategy"]["matrix"]
    if NETLIST_SHARD not in matrix["shard"] or NETLIST_SHARD == matrix["total"][0] - 1:
        raise ValueError(WORKERS + ": no regular worker owns the netlist-level suite")
    netlist = settled({**worker, "timeout-minutes": WORKER_TIMEOUT, "steps": [
        step for step in worker["steps"] if step_shard(step) in (None, NETLIST_SHARD) and step not in built]},
        NETLIST_SHARD, matrix["total"][0])
    if "matrix." in str(netlist):
        raise ValueError(NETLIST_JOB + ": reads a matrix it does not have")
    take_tool(netlist, tool_check(built[1]))
    matrix["shard"].remove(NETLIST_SHARD)
    worker["steps"] = [step for step in worker["steps"] if step not in own]
    worker["env"] = {WORKER_VARIABLE: source["env"].pop(WORKER_VARIABLE)}
    named = [job_id for job_id, job in {**source["jobs"], NETLIST_JOB: netlist}.items()
             if job_id != WORKERS and WORKER_VARIABLE in str(job)]
    if named:
        raise ValueError(WORKER_VARIABLE + " is read outside " + WORKERS + ": " + ", ".join(named))
    source["jobs"] = {key: value for job_id, job in source["jobs"].items()
                      for key, value in ((job_id, job), *(((NETLIST_JOB, netlist),) if job_id == WORKERS else ()))}


def generate(source: dict) -> dict:
    """Retain source gates, install ownership and budgets while exposing case legs."""
    source = copy.deepcopy(source)
    total = len(WORKER_OVERHEAD_SECONDS)
    worker = source["jobs"]["verilator-shards"]
    # The template's own worker count names its dedicated milan_dp arm and verifier.
    template_total = worker["strategy"]["matrix"]["total"][0]
    dedicated_arm = (str(template_total - 1)
                     + ') test "$(cat "$RUNNER_TEMP/owned-suites")" = milan_dp ;;\n')
    template_expect = "--expect " + str(template_total)
    worker["strategy"]["matrix"] = {"shard": list(range(total)), "total": [total]}
    for step in worker["steps"]:
        if step.get("name") == "Prove specialized suite ownership":
            # Literal block indentation is removed by YAML; match the parsed body.
            if step["run"].count("  " + dedicated_arm) != 1:
                raise ValueError("template ownership step lacks its dedicated milan_dp arm")
            step["run"] = step["run"].replace("--shard", "--ci-pieces --shard").replace(
                "  " + dedicated_arm, "")
        if step.get("name") == "Run this exhaustive suite shard":
            step["run"] = step["run"].replace("--shard", "--ci-pieces --no-preflight --shard")
    worker["timeout-minutes"] = "${{ matrix.shard == " + str(total - 1) + " && 60 || " + str(WORKER_TIMEOUT) + " }}"
    jobs = {}
    for job_id, job in source["jobs"].items():
        if job_id == "verilator-shards":
            jobs[PREFLIGHT_JOB] = preflight_job(worker)
        jobs[job_id] = job
    source["jobs"] = jobs
    source["jobs"]["yosys-shards"]["timeout-minutes"] = 29
    separate_netlist_shard(source)
    separate_yosys_build(source)
    for suite in PIECE_SECONDS:
        source["jobs"]["union-" + suite] = union_job(suite)
    aggregate = source["jobs"]["verilator-suites"]
    aggregate["timeout-minutes"] = 3
    aggregate["needs"].extend("union-" + suite for suite in PIECE_SECONDS)
    aggregate["needs"].extend((PREFLIGHT_JOB, NETLIST_JOB))
    # The original aggregate still verifies every worker's target SHA first.
    for step in aggregate["steps"]:
        if step.get("name") == "Require every shard to have validated this run's SHA":
            if step["run"].count(template_expect + " ") != 1:
                raise ValueError("template verifier lacks its worker-count expectation")
            step["run"] = step["run"].replace(template_expect + " ", "--expect " + str(total) + " ")
        if step.get("name") == "Prove exhaustive ownership and tally every log":
            step["run"] = """python3 scripts/ci_suite_collect.py \
  --workers "$RUNNER_TEMP/all-suite-logs" --unions "$RUNNER_TEMP/suite-unions" \
  --output "$RUNNER_TEMP/complete-suite-logs" --head "$GITHUB_SHA"
python3 scripts/suite_tally.py "$RUNNER_TEMP/complete-suite-logs" --quiet \
  --expect-suite-root tb/verilator
"""
    aggregate["steps"].insert(2, {
        "name": "Download verified suite unions", "uses": "actions/download-artifact@v4",
        "continue-on-error": True,
        "with": {"pattern": "suite-union-*", "path": "${{ runner.temp }}/suite-unions"},
    })
    aggregate["steps"].append({
        "name": "Require every case union to succeed", "if": "${{ always() }}",
        "env": {"UNION_NEEDS": "${{ toJSON(needs) }}"},
        "run": """python3 - <<'PY'
import json, os
needs = json.loads(os.environ['UNION_NEEDS'])
assert all(row['result'] == 'success' for row in needs.values()), needs
PY
""",
    })
    aggregate["steps"].insert(1, inventory_dependencies())
    aggregate["steps"].extend(preflight_checks())
    return source
