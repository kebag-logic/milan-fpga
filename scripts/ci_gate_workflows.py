#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Generate parallel gate jobs from the original, contract-checked step inventory.

Templates retain the ordered commands and setup. The generator schedules existing
steps, assigns receipt identifiers and adds a fail-closed public aggregate.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import re
import shlex

import yaml


ROOT = Path(__file__).resolve().parents[1]
CARRIERS = {"docs": "docs-check", "elaborate": "elaborate"}
TEMPLATES = {name: ".github/ci-templates/" + name + ".yml"
             for name in (*CARRIERS, "rtl", "rtl-fast")}
#: The docs steps that run on a worker of their own (#1008), each whole, with its command and receipt unchanged.
#: Over the 20 measured runs docs-gates-0 reached 1717 s and docs-gates-2 1389 s. The firmware controls (at most
#: 479 s) and the two contract gates (373 s and 109 s) take worker 3, the saved-state writer (603 s) worker 4.
#: By the policy table's component-maxima rule (docs/testing/CI_WORKFLOWS.md: each step's largest window, setup
#: included), worker 3 projects at 1237 s, 961 s of those steps and 276 s of setup, and docs-gates-1, which no
#: move here touches, stays at 1302 s.
DOCS_WORKERS = {"Compiler-absent firmware controls": 3, "Saved-state writer gate": 4,
                "CI event and SHA contract gate": 3, "Local act runner contract gate": 3}
#: The one template step per workflow whose driver command is divided by its
#: measured gate legs (scripts/ci_builder_legs.py), and the worker each leg
#: runs on: the docs legs beside the contract gates, the elaboration legs
#: beside the LiteX aggregate.
BUILDER_SPLIT = {"docs": "End-station builder gates", "elaborate": "Elaboration gates"}
BUILDER_WORKERS = {"docs": (1, 2), "elaborate": (0, 1)}
DRIVER_COMMAND = "python3 sw/builder/test_builder.py"
#: The first docs step that reads a submodule the builder's checkout leaves out: the job fetches them before it.
INVENTORY_READER = "Transmit bound gate"
#: The template step whose standalone LiteX simulations are divided by their
#: measured legs (scripts/ci_litex_legs.py), and the worker each leg runs on.
#: Run whole after builder leg 1 on worker 1 they held that job within a
#: minute of its 45-minute limit (#737). Only these workers carry LITEX_SETUP:
#: the Verilator one member needs and the runtime packages another links with.
LITEX_SPLIT = {"elaborate": "Standalone LiteX simulation aggregate"}
LITEX_WORKERS = {"elaborate": (2, 3, 4)}
LITEX_COMMAND = "scripts/run_litex_sims.sh"
LITEX_SETUP = {"Cache the pinned Verilator build", "Build Verilator from source on cache miss",
               "Put Verilator on PATH and prove the version", "Install the control firmware's runtime packages"}
#: The shared caches only the builder workers restore and save. actions/cache@v4 saves on every miss, so a
#: LiteX worker that never runs the elaboration saved an empty CPU metadata entry under the builders' key,
#: and a later worker restored it (#737). The LiteX workers therefore carry none of these steps, and every
#: LiteX run installs and generates them cold; they keep the Verilator cache, which only they populate. Of
#: the builders, only the one that generates the CPU metadata carries its cache (METADATA_STEPS).
BUILDER_CACHES = {"elaborate": ("Cache verified sv2v archive", "Cache the pinned pip downloads",
                                "Cache the generated CPU metadata")}
#: The two steps that download the Scala build dependencies, in this order, on every worker: the first starts
#: the one deadline (ci_scala_deps.DEADLINE) and the second reads it, so a stalled transfer in either is killed
#: by it, and the worker's timeout must hold it and the time around it (#1055).
SCALA_DOWNLOADS = {"elaborate": (("Install sbt", "archive"), ("Fetch the Scala build dependencies", "fetch"))}
#: Each gate's own logs, kept per worker beside the receipt: the Scala fetch attempts on every worker and, on a
#: LiteX worker, every simulation's log and verdict row (#1055).
GATE_LOGS = {"elaborate": "${{ runner.temp }}/scala-deps/"}
LITEX_LOGS = "${{ runner.temp }}/litex-sim-logs/"
#: The CPU metadata cache and the step that fills the directory it saves. One job carries them: the builder
#: worker whose leg holds the gates ci_builder_legs.py names for --require-elaboration, which elaborate the SoC
#: through the interpreter and so generate the metadata. The other builder leg neither generates nor reads it,
#: and its save of the empty directory took the key in every cited run. No LiteX worker carries them, so that
#: one job alone saves the key; test_ctrl_memory generates its own on its worker (#737).
METADATA_STEPS = {"elaborate": ("Cache the generated CPU metadata",
                                "Keep the generated CPU netlist arguments for the next run")}
#: The carriers whose aggregate fetches the head alone, and every aggregate's limit. The elaborate aggregate reads
#: the head's tree and nothing else: its receipts' source identity, the template and the runners' inventories.
#: Its full-history fetch took 260 seconds against this limit in run 41678609075 and grows with the branch
#: count. Fetching the head, it projects at 111 seconds: the largest depth-one checkout over the cited runs, 26,
#: plus its largest span less its checkout, 85, most of it before its first step. Three minutes leaves 69 seconds
#: of margin (#737).
HEAD_ONLY_AGGREGATES = {"elaborate"}
AGGREGATE_TIMEOUT = 3
SETUP_PREFIXES = ("Install ", "Cache ", "Fetch ", "Apply ", "Place ", "Put ", "Keep ")
#: rtl-fast builds its pinned Yosys once, in a job of its own (#789). The
#: template keeps the build in yosys-elaboration; the generator moves it, and
#: the moved key binds the pinned version, the build recipe and the runner
#: image instead of every workflow file. A workflow edit then rebuilds nothing,
#: and a recipe change rebuilds in a job whose only work is the build.
FAST_TOOL_JOB = "yosys-tool"
FAST_TOOL_CONSUMER = "yosys-elaboration"
#: The census legs carry the consumer's own Yosys recipe and restore the same tree (#1008). Built in each
#: of five legs on a miss, it took 732 to 838 s of a leg's window in 6 of the 20 measured runs.
#: split-cdc built its own on a miss too, which made it 2 or 9 min long depending on which job came first.
FAST_TOOL_SHARED = ("publication-census-legs", "split-cdc")
#: The workflows that build the pinned Yosys, each once and in its FAST_TOOL_JOB, under one key: main() refuses
#: two keys, so whichever tool job runs second restores the first one's tree. No other job builds it.
TOOL_WORKFLOWS = ("rtl-fast", "rtl")
TOOL_TREE = "/opt/yosys"
#: Every job that builds, restores or unpacks the tree runs this check (scripts/ci_yosys_tree.py) as its next step.
TOOL_CHECK = "Check the pinned Yosys tree"
FAST_AGGREGATE = "rtl-fast"
#: The owner's 30-minute hosted budget (#789); no job's timeout is raised.
FAST_TOOL_TIMEOUT = 30
YOSYS_BUILD_STEPS = ("Cache the pinned Yosys build", "Build Yosys from source on cache miss")
FAST_TOOL_RESTORE = "Restore the pinned Yosys build"
WORKFLOW_FILES_DIGEST = "${{ hashFiles('.github/workflows/*.yml') }}"
#: The derivation's stand-in for the tool key's recipe digest. generate() replaces it once the tool job is
#: emitted as it runs, so the digest also covers what the transforms after the derivation add to the build:
#: the job budget step's exports, the package-index steps and the rewritten install line (#789).
FAST_TOOL_RECIPE = "recipe-{build-inputs}"
#: Tool job keys that only schedule it; every other job key is build environment and is digested.
FAST_TOOL_SCHEDULING = ("name", "needs", "if", "timeout-minutes")
#: yosys-elaboration's job keys the moved build ran under, so the tool job carries them. Any other job key
#: is refused rather than dropped from the build.
FAST_TOOL_CARRIED = ("runs-on", "env", "defaults")
#: The runtime evidence pair, the only steps the tool job runs after its build. They write only under
#: $RUNNER_TEMP, so nothing outside the digest runs between the build and the cache save.
FAST_TOOL_EVIDENCE = ("ci_record", "ci_upload")
#: A repository file a run body names, such as `scripts/ci_install_cache.py`, which prepares the package
#: index the build installs from. Absolute and `$VAR/` paths are the runner's, not the repository's.
REPOSITORY_READ = re.compile(r"(?<![\w.$/~-])(?:\./)?((?:[\w-]+/)+[\w.-]+\.(?:py|sh|txt|json|ya?ml|toml|cfg|patch|mk))"
                             r"(?![\w/])")


class Dumper(yaml.SafeDumper):
    """Each generated step owns its mapping; never emit YAML reference aliases."""

    def increase_indent(self, flow: bool = False, indentless: bool = False) -> None:
        """Keep source-like nested step indentation for dependency readers."""
        return super().increase_indent(flow, False)

    def ignore_aliases(self, _data: object) -> bool:
        """Keep generated workflow identities explicit."""
        return True


def represent_text(dumper: Dumper, value: str) -> yaml.ScalarNode:
    """Keep full shell scripts as literal blocks, preserving their exact text."""
    return dumper.represent_scalar("tag:yaml.org,2002:str", value,
                                   style="|" if "\n" in value else None)


Dumper.add_representer(str, represent_text)


def setup(step: dict) -> bool:
    """Identify the existing setup steps; all other template steps belong to the union."""
    uses = step.get("uses", "")
    return (uses.startswith(("actions/checkout@", "actions/setup-", "actions/cache@"))
            or step.get("id") == "scope"
            or step.get("name", "").startswith(SETUP_PREFIXES)
            or step.get("name") == "Build Verilator from source on cache miss")


def divided(case: dict, workers: tuple[int, ...], kind: str, legs: int) -> list[dict]:
    """One case per measured leg of a divided step, each on its own worker."""
    return [{**case, "id": case["id"] + "_" + str(leg), "leg": workers[leg], kind: leg,
             "name": case["name"] + ", leg " + str(leg) + " of " + str(legs)} for leg in range(legs)]


def case_inventory(name: str, template: dict) -> list[dict]:
    """Derive gate identities and leg membership from the original ordered steps."""
    from ci_builder_legs import LEGS
    from ci_litex_legs import LEGS as LITEX_LEGS
    original = template["jobs"][CARRIERS[name]]["steps"]
    workers = BUILDER_WORKERS[name]
    if len(workers) != LEGS:
        raise ValueError(name + ": builder legs and their workers differ in number")
    if len(LITEX_WORKERS.get(name, ())) != (LITEX_LEGS if name in LITEX_SPLIT else 0):
        raise ValueError(name + ": LiteX legs and their workers differ in number")
    if set(LITEX_WORKERS.get(name, ())) & set(workers):
        # A LiteX leg after a builder leg in one job is the shape that reached the 45-minute limit (#737).
        raise ValueError(name + ": a LiteX leg shares a worker with a builder leg")
    cases = []
    for index, step in enumerate(original):
        if setup(step):
            continue
        case = {"id": "gate_" + str(index), "index": index,
                "name": step.get("name", "Run " + step.get("uses", "")),
                "condition": step.get("if", "success()"),
                "leg": DOCS_WORKERS.get(step.get("name"), 0) if name == "docs" else 0}
        if step.get("name") == BUILDER_SPLIT[name]:
            cases.extend(divided(case, workers, "builder", LEGS))
        elif step.get("name") == LITEX_SPLIT.get(name):
            cases.extend(divided(case, LITEX_WORKERS[name], "litex", LITEX_LEGS))
        else:
            cases.append(case)
    if not any(case["leg"] == 0 for case in cases):
        raise ValueError(name + ": no gate on the first worker")
    if sum("builder" in case for case in cases) != LEGS:
        raise ValueError(name + ": missing or ambiguous builder gate command")
    if sum("litex" in case for case in cases) != (LITEX_LEGS if name in LITEX_SPLIT else 0):
        raise ValueError(name + ": missing or ambiguous LiteX simulation command")
    if len({case["name"] for case in cases}) != len(cases):
        raise ValueError(name + ": duplicate gate names")
    return cases


def worker_legs(name: str, template: dict) -> list[int]:
    """Derive every required worker from the original gate inventory."""
    return sorted({case["leg"] for case in case_inventory(name, template)})


def worker_id(name: str, leg: int) -> str:
    """A concrete job the public carrier must require."""
    return name + "-gates-" + str(leg)


def split_builder_run(step: dict) -> tuple[list[str], str]:
    """A divided step's preparation lines and its one driver command, which ends it."""
    *preparation, command = step["run"].strip().split("\n")
    if (not command.startswith(DRIVER_COMMAND + " ")
            or any("sw/builder/test_builder.py" in line for line in preparation)):
        raise ValueError("the divided builder step must end in its one driver command")
    return preparation, command


def builder_command(name: str, template: dict) -> list[str]:
    """The template's divided driver command; its requirement flags are the union's."""
    steps = [step for step in template["jobs"][CARRIERS[name]]["steps"]
             if step.get("name") == BUILDER_SPLIT[name]]
    if len(steps) != 1:
        raise ValueError(name + ": missing or ambiguous builder gate command")
    return shlex.split(split_builder_run(steps[0])[1])


def builder_leg_step(step: dict, case: dict) -> dict:
    """The template's own builder step, its driver command run for one measured leg with its receipt."""
    preparation, command = split_builder_run(step)
    kept = {key: copy.deepcopy(value) for key, value in step.items() if key != "run"}
    kept["name"] = case["name"]
    kept["run"] = ("".join(line + "\n" for line in preparation)
                   + "python3 scripts/ci_builder_legs.py run " + str(case["builder"])
                   + ' --receipt "$RUNNER_TEMP/gate-results/builder-leg-' + str(case["builder"])
                   + '.json" -- ' + command + "\n")
    return kept


def split_litex_run(step: dict) -> tuple[list[str], str]:
    """A divided simulation step's preparation lines and its one aggregate command, which ends it.

    A preparation line may run the runner's own --selftest, which runs no simulation, and nothing else of it."""
    *preparation, command = step["run"].strip().split("\n")
    if (shlex.split(command)[:1] != [LITEX_COMMAND] or len(shlex.split(command)) != 2
            or shlex.split(command)[1].startswith("-")
            or any(LITEX_COMMAND in line and line.strip() != LITEX_COMMAND + " --selftest"
                   for line in preparation)):
        raise ValueError("the divided LiteX step must end in its one aggregate command")
    return preparation, command


def litex_leg_step(step: dict, case: dict) -> dict:
    """The template's own simulation step, its aggregate command run for one measured leg with its receipt."""
    preparation, command = split_litex_run(step)
    kept = {key: copy.deepcopy(value) for key, value in step.items() if key != "run"}
    kept["name"] = case["name"]
    kept["run"] = ("".join(line + "\n" for line in preparation)
                   + "python3 scripts/ci_litex_legs.py run " + str(case["litex"])
                   + ' --receipt "$RUNNER_TEMP/gate-results/litex-leg-' + str(case["litex"])
                   + '.json" -- ' + command + "\n")
    return kept


def gate_artifact(name: str, leg: int, attempt: str, kind: str = "gate") -> str:
    """Keep a worker's receipts (kind gate) and logs (gate-logs) from separate attempts distinct even when the head is
    unchanged: a re-run attempt uploads into the same run, where a name already taken is refused."""
    return kind + "-" + name + "-" + str(leg) + "-${{ github.sha }}-attempt-${{ " + attempt + " }}"


def collection_steps(name: str, leg: int) -> list[dict]:
    """Observe completed source steps even on failure, then retain the actual evidence."""
    destination = "$RUNNER_TEMP/gate-results/receipt.json"
    retained = "${{ runner.temp }}/gate-results/receipt.json"
    if leg in BUILDER_WORKERS[name]:
        retained += "\n${{ runner.temp }}/gate-results/builder-leg-*.json\n"
    if leg in LITEX_WORKERS.get(name, ()):
        retained += "\n${{ runner.temp }}/gate-results/litex-leg-*.json\n"
    logs = [path for path in (GATE_LOGS.get(name),
                              LITEX_LOGS if leg in LITEX_WORKERS.get(name, ()) else None) if path]
    kept = [{"name": "Upload the gate logs", "if": "${{ always() }}", "uses": "actions/upload-artifact@v4",
             "with": {"name": gate_artifact(name, leg, "github.run_attempt", "gate-logs"),
                      "path": "".join(path + "\n" for path in logs), "if-no-files-found": "ignore"}}] if logs else []
    return [
        {"name": "Record executed gate outcomes", "if": "${{ always() }}",
         "env": {"CI_GATE_STEPS": "${{ toJSON(steps) }}",
                 "CI_GATE_SCOPE": "${{ steps.scope.outputs.rtl }}"},
         "run": ("python3 scripts/ci_gate_receipts.py record --workflow " + name
                 + " --leg " + str(leg) + ' --output "' + destination + '"\n')},
        {"name": "Upload executed gate outcomes", "if": "${{ always() }}",
         "uses": "actions/upload-artifact@v4",
         "with": {"name": gate_artifact(name, leg, "github.run_attempt"),
                  "path": retained, "if-no-files-found": "error"}},
        *kept,
    ]


def scala_deadline(name: str, template: dict, workflow: dict) -> dict:
    """Every worker downloads the Scala build dependencies under one deadline its timeout holds (#1055).

    Each step of SCALA_DOWNLOADS must appear once, in order, and run its ci_scala_deps.py operation with the
    shared deadline; without it, the step's attempts are bounded only by their own limits, and a renamed or
    reordered step would start a second deadline. The worker's timeout must hold the whole deadline and the
    time around it, so that every attempt of both steps ends before the job is cancelled."""
    from ci_scala_deps import BUDGET, DEADLINE, RESERVE
    for leg in worker_legs(name, template) if name in SCALA_DOWNLOADS else ():
        job = workflow["jobs"][worker_id(name, leg)]
        names = [step.get("name") for step in job["steps"]]
        for step_name, operation in SCALA_DOWNLOADS[name]:
            if names.count(step_name) != 1:
                raise ValueError(worker_id(name, leg) + ": the download step `" + step_name
                                 + "` is missing, repeated or renamed")
            run = job["steps"][names.index(step_name)].get("run", "")
            if ("scripts/ci_scala_deps.py " + operation + " " not in run
                    or '--deadline "' + DEADLINE + '"' not in run):
                raise ValueError(worker_id(name, leg) + ": `" + step_name + "` does not run `ci_scala_deps.py "
                                 + operation + "` under the shared deadline (--deadline \"" + DEADLINE + "\")")
        order = [names.index(step_name) for step_name, _ in SCALA_DOWNLOADS[name]]
        if order != sorted(order):
            raise ValueError(worker_id(name, leg) + ": the Scala download steps are out of order")
        if job["timeout-minutes"] * 60 < BUDGET + RESERVE:
            raise ValueError(worker_id(name, leg) + ": a timeout of " + str(job["timeout-minutes"])
                             + " minutes cannot hold the Scala downloads' " + str(BUDGET) + " s deadline and the "
                             + str(RESERVE) + " s around it")
    return workflow


def aggregate(name: str, template: dict) -> dict:
    """Retain the protected name, requiring both successful jobs and the actual union."""
    from ci_runtime_workflows import reader_setup
    checkout = copy.deepcopy(template["jobs"][CARRIERS[name]]["steps"][0])
    if not str(checkout.get("uses", "")).startswith("actions/checkout@"):
        raise ValueError(name + ": original checkout must stay first")
    if name in HEAD_ONLY_AGGREGATES:
        # actions/checkout's default depth fetches the head alone (#737).
        checkout.get("with", {}).pop("fetch-depth", None)
        if not checkout.get("with", True):
            del checkout["with"]
    downloads = []
    for leg in worker_legs(name, template):
        worker = worker_id(name, leg)
        downloads.append({"name": "Download executed gate outcomes for " + worker,
                          "uses": "actions/download-artifact@v4", "continue-on-error": True,
                          "with": {"name": gate_artifact(name, leg, "needs." + worker + ".outputs.receipt_attempt"),
                                   "path": "${{ runner.temp }}/gate-results/" + worker}})
    return {"runs-on": "ubuntu-24.04", "timeout-minutes": AGGREGATE_TIMEOUT,
            "needs": [worker_id(name, leg) for leg in worker_legs(name, template)], "if": "${{ always() }}",
            "steps": [checkout, *reader_setup(), *downloads,
                      {"name": "Require every gate exactly once",
                       "env": {"CI_GATE_NEEDS": "${{ toJSON(needs) }}"},
                       "run": ("python3 scripts/ci_gate_receipts.py verify --workflow " + name
                               + ' --root "$RUNNER_TEMP/gate-results" --head "$GITHUB_SHA"'
                               + ' --output "$RUNNER_TEMP/gate-union.json"\n')},
                      {"name": "Upload verified gate union", "uses": "actions/upload-artifact@v4",
                       "with": {"name": "gate-union-" + name + "-${{ github.sha }}",
                                "path": "${{ runner.temp }}/gate-union.json", "if-no-files-found": "error"}}]
            }


def recipe_digest(inputs: dict) -> str:
    """The build inputs, every key included, as one digest."""
    return hashlib.sha256(json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def tool_check(build: dict) -> dict:
    """The step that refuses an incomplete or foreign tree, bound to the commit the build step checks out."""
    commit, = re.findall(r'rev-parse HEAD\)" = "([0-9a-f]{40})"', build["run"])
    return {"name": TOOL_CHECK,
            "run": 'python3 scripts/ci_yosys_tree.py --version "$YOSYS_VERSION" --commit ' + commit + "\n"}


def fast_tool_key(cache: dict, image: str, owner: str = FAST_TOOL_CONSUMER) -> str:
    """The template key, its workflow-file digest replaced by the recipe stand-in and the runner image."""
    key = cache["with"]["key"]
    if key.count(WORKFLOW_FILES_DIGEST) != 1:
        raise ValueError(owner + ": Yosys cache key lacks its one workflow-file digest")
    return key.replace(WORKFLOW_FILES_DIGEST, FAST_TOOL_RECIPE + "-" + image)


def fast_tool_inputs(workflow: dict, packaging: list[dict]) -> tuple[dict, list[str]]:
    """What the emitted tool job feeds its build, and the repository files those steps name.

    The inputs are the workflow's `env` and `defaults`, the tool job's keys other than its scheduling ones,
    and every step up to and including the build as it runs, the moved cache step's own key aside. Make
    reads every environment variable as a variable of the same name, so no `env` entry is left out as
    unrelated (#789). `packaging` is what the job may run after the build beside its evidence pair, each step
    exactly as given: the tree check and rtl's archive of the tree, which only read it."""
    tool = workflow["jobs"][FAST_TOOL_JOB]
    names = [step.get("name") for step in tool["steps"]]
    if [name for name in names if name in YOSYS_BUILD_STEPS] != list(YOSYS_BUILD_STEPS):
        raise ValueError(FAST_TOOL_JOB + ": missing or reordered Yosys build recipe")
    end = names.index(YOSYS_BUILD_STEPS[1]) + 1
    after = tool["steps"][end:]
    if [{key: value for key, value in step.items() if key != "id"} for step in after[:len(packaging)]] == packaging:
        after = after[len(packaging):]
    if [step.get("id") for step in after] != list(FAST_TOOL_EVIDENCE):
        raise ValueError(FAST_TOOL_JOB + ": steps after the build that its key does not bind: " + ", ".join(
            str(step.get("name", step.get("id"))) for step in after if step.get("id") not in FAST_TOOL_EVIDENCE))
    steps = copy.deepcopy(tool["steps"][:end])
    del steps[names.index(YOSYS_BUILD_STEPS[0])]["with"]["key"]
    inputs = {"workflow": {key: workflow.get(key) for key in ("env", "defaults")},
              "job": {**{key: value for key, value in tool.items() if key not in (*FAST_TOOL_SCHEDULING, "steps")},
                      "steps": steps}}
    return inputs, sorted({path for step in steps for path in REPOSITORY_READ.findall(step.get("run", ""))})


def bind_fast_tool_key(workflow: dict, restores: tuple[str, ...] = (FAST_TOOL_CONSUMER, *FAST_TOOL_SHARED),
                       packaging: list[dict] | None = None) -> None:
    """Replace the recipe stand-in in the tool cache and its `restores` with the digest of the build inputs.

    A repository file the build's steps name is bound by its content through `hashFiles`, which every job
    evaluates on the same checkout; the workflow files are never among them."""
    inputs, reads = fast_tool_inputs(workflow, packaging or [])
    recipe = "recipe-" + recipe_digest(inputs)
    if reads:
        recipe += "-${{ hashFiles(" + ", ".join("'" + path + "'" for path in reads) + ") }}"
    keyed = [(job_id, step.get("name")) for job_id, job in workflow["jobs"].items() for step in job["steps"]
             if FAST_TOOL_RECIPE in str(step.get("with", {}).get("key", ""))]
    if keyed != [(FAST_TOOL_JOB, YOSYS_BUILD_STEPS[0]), *((job_id, FAST_TOOL_RESTORE) for job_id in restores)]:
        raise ValueError(FAST_TOOL_JOB + ": the recipe stand-in must key exactly its cache and its restores")
    for job_id, name in keyed:
        step = next(step for step in workflow["jobs"][job_id]["steps"] if step.get("name") == name)
        step["with"]["key"] = step["with"]["key"].replace(FAST_TOOL_RECIPE, recipe)


def tool_key(workflow: dict) -> str:
    """The key under which a generated workflow's tool job caches the pinned Yosys."""
    step, = (step for step in workflow["jobs"][FAST_TOOL_JOB]["steps"] if step.get("name") == YOSYS_BUILD_STEPS[0])
    return step["with"]["key"]


def require_one_tool_key(workflows: dict[str, dict]) -> None:
    """One key for every workflow that builds the pinned Yosys, and no other build, cache or version of it.

    Equal keys mean equal build inputs, so the tool job that runs second restores the other's tree. Unequal
    ones would only cost a second build, but nothing else would tell that the two recipes had parted."""
    keys = {name: tool_key(workflows[name]) for name in TOOL_WORKFLOWS}
    if len(set(keys.values())) != 1:
        raise ValueError("the pinned Yosys has more than one cache key, so its build inputs differ between: "
                         + "; ".join(name + " " + key for name, key in keys.items()))
    key, = set(keys.values())
    check = tool_check(next(step for step in workflows[TOOL_WORKFLOWS[0]]["jobs"][FAST_TOOL_JOB]["steps"]
                            if step.get("name") == YOSYS_BUILD_STEPS[1]))
    for name, workflow in workflows.items():
        for job_id, job in workflow["jobs"].items():
            for step in job["steps"]:
                if problem := tool_step_problem(step, job_id == FAST_TOOL_JOB and name in TOOL_WORKFLOWS, key):
                    raise ValueError("the pinned Yosys " + problem + ": " + name + " " + job_id + ", "
                                     + str(step.get("name")))
            unchecked = [step.get("name") for step, after in zip(job["steps"], [*job["steps"][1:], {}])
                         if step.get("name") in (FAST_TOOL_RESTORE, YOSYS_BUILD_STEPS[1])
                         and {key: value for key, value in after.items() if key != "id"} != check]
            if unchecked:
                raise ValueError("the pinned Yosys tree is not checked after " + unchecked[0] + ": " + name + " "
                                 + job_id)
            if "YOSYS_VERSION" in job.get("env", {}):
                raise ValueError("the pinned Yosys has its version set again: " + name + " " + job_id)


def tool_step_problem(step: dict, tool: bool, key: str) -> str | None:
    """What a step does to the pinned Yosys that only the tool jobs may do, or None.

    A tool job caches the tree under the one key and builds it in its one build step. Any other step may only
    restore that exact key or, by the names below, unpack this run's archive and link the binaries. A build is
    known by the upstream repository or its source directory, wherever it is checked out."""
    from ci_suite_workflows import YOSYS_INSTALL, YOSYS_UNPACK, package_tool
    name, run, given = step.get("name"), step.get("run", ""), step.get("with", {})
    if "YOSYS_VERSION" in step.get("env", {}) or re.search(r"\bYOSYS_VERSION=", run):
        return "has its version set again"
    if re.search(r"yosyshq/yosys|yosys-src", run, re.IGNORECASE):
        return None if tool and name == YOSYS_BUILD_STEPS[1] else "is built outside its tool jobs"
    if TOOL_TREE in str(given.get("path", "")):
        exact = {"path": TOOL_TREE, "key": key}
        if tool and name == YOSYS_BUILD_STEPS[0] and given == exact:
            return None
        restores = not tool and name == FAST_TOOL_RESTORE and given == {**exact, "fail-on-cache-miss": True}
        return None if restores else "has another cache"
    linked = [YOSYS_INSTALL, YOSYS_UNPACK] if not tool else [packed["name"] for packed in package_tool()]
    if re.search(r"/opt\b", run) and "yosys" in run and name not in linked:
        return "is written by an unknown step"
    return None


def result_binding(job_id: str) -> tuple[str, str]:
    """The fast verdict's environment name and value for one needed job's result."""
    return job_id.upper().replace("-", "_") + "_RESULT", "${{ needs." + job_id + ".result }}"


def require_fast_tool(verdict_job: dict) -> None:
    """A failed tool job skips yosys-elaboration, so the verdict reads the tool's result too and names the cause."""
    tool, tool_value = result_binding(FAST_TOOL_JOB)
    consumer, _ = result_binding(FAST_TOOL_CONSUMER)
    steps = verdict_job["steps"]
    if FAST_TOOL_CONSUMER not in verdict_job["needs"] or len(steps) != 1 or consumer not in steps[0]["env"]:
        raise ValueError(FAST_AGGREGATE + ": verdict lacks its yosys-elaboration result")
    verdict_job["needs"].insert(verdict_job["needs"].index(FAST_TOOL_CONSUMER), FAST_TOOL_JOB)
    verdict = steps[0]
    env = {}
    for name, value in verdict["env"].items():
        if name == consumer:
            env[tool] = tool_value
        env[name] = value
    verdict["env"] = env
    lines = verdict["run"].split("\n")
    pair = '"' + FAST_TOOL_CONSUMER + ":$" + consumer + '" \\'
    found = [index for index, line in enumerate(lines) if line.strip() == pair]
    if len(found) != 1:
        raise ValueError(FAST_AGGREGATE + ": verdict lacks its one yosys-elaboration result pair")
    line = lines[found[0]]
    lines.insert(found[0], line[:len(line) - len(line.lstrip())] + '"' + FAST_TOOL_JOB + ":$" + tool + '" \\')
    verdict["run"] = "\n".join(lines)


def fast_yosys_tool(source: dict) -> dict:
    """Build Yosys in its own job; yosys-elaboration restores that exact tree or fails (#789)."""
    jobs = source["jobs"]
    consumer = jobs[FAST_TOOL_CONSUMER]
    names = [step.get("name") for step in consumer["steps"]]
    if (FAST_TOOL_JOB in jobs or [name for name in names if name in YOSYS_BUILD_STEPS] != list(YOSYS_BUILD_STEPS)
            or names[names.index(YOSYS_BUILD_STEPS[0]) + 1] != YOSYS_BUILD_STEPS[1]):
        raise ValueError(FAST_TOOL_CONSUMER + ": missing or reordered Yosys build recipe")
    checkout = consumer["steps"][0]
    if not str(checkout.get("uses", "")).startswith("actions/checkout@"):
        raise ValueError(FAST_TOOL_CONSUMER + ": original checkout must stay first")
    unmodelled = sorted(set(consumer) - {"steps", *FAST_TOOL_SCHEDULING, *FAST_TOOL_CARRIED})
    if unmodelled:
        raise ValueError(FAST_TOOL_CONSUMER + ": job keys the tool job does not carry into the build: "
                         + ", ".join(unmodelled))
    at = names.index(YOSYS_BUILD_STEPS[0])
    cache, build = consumer["steps"][at:at + 2]
    key = fast_tool_key(cache, consumer["runs-on"])
    moved = copy.deepcopy(cache)
    moved["with"]["key"] = key
    tool = {"name": "Prepare pinned Yosys", "runs-on": consumer["runs-on"], "timeout-minutes": FAST_TOOL_TIMEOUT,
            "needs": copy.deepcopy(consumer["needs"]), "if": consumer["if"],
            **{carried: copy.deepcopy(consumer[carried]) for carried in FAST_TOOL_CARRIED[1:] if carried in consumer},
            "steps": [copy.deepcopy(checkout), moved, copy.deepcopy(build), tool_check(build)]}
    needs = consumer["needs"]
    consumer["needs"] = [*([needs] if isinstance(needs, str) else needs), FAST_TOOL_JOB]
    # The tool job's exact tree or a refusal: no fallback key, and no build here.
    restore = {"name": FAST_TOOL_RESTORE, "uses": cache["uses"],
               "with": {"path": cache["with"]["path"], "key": key, "fail-on-cache-miss": True}}
    consumer["steps"][at:at + 2] = [restore, tool_check(build)]
    for shared_id in FAST_TOOL_SHARED:
        # A job restores the tree only if it carries the consumer's recipe unchanged, on the same runner.
        shared = jobs[shared_id]
        held = [step.get("name") for step in shared["steps"]]
        if ([name for name in held if name in YOSYS_BUILD_STEPS] != list(YOSYS_BUILD_STEPS)
                or shared["runs-on"] != consumer["runs-on"]
                or shared["steps"][held.index(YOSYS_BUILD_STEPS[0]):][:2] != [cache, build]):
            raise ValueError(shared_id + ": its Yosys recipe is not " + FAST_TOOL_CONSUMER + "'s")
        where = held.index(YOSYS_BUILD_STEPS[0])
        shared["steps"][where:where + 2] = [copy.deepcopy(restore), tool_check(build)]
        needs = shared["needs"]
        shared["needs"] = [*([needs] if isinstance(needs, str) else needs), FAST_TOOL_JOB]
    require_fast_tool(jobs[FAST_AGGREGATE])
    ordered = {}
    for job_id, job in jobs.items():
        if job_id == FAST_TOOL_CONSUMER:
            ordered[FAST_TOOL_JOB] = tool
        ordered[job_id] = job
    source["jobs"] = ordered
    return source


def gate_graph(name: str, template: dict) -> dict:
    """Preserve ordered bodies, conditions, bindings and source checkout in each leg."""
    source = copy.deepcopy(template)
    if True in source:
        source["on"] = source.pop(True)
    if name not in CARRIERS:
        if name == "rtl":
            from ci_suite_workflows import generate as suite_workflows
            return suite_workflows(source)
        if name == "rtl-fast":
            from ci_fast_legs import generate as fast_legs
            return fast_yosys_tool(fast_legs(source))
        return source
    original = source["jobs"].pop(CARRIERS[name])
    cases: dict[int, list[dict]] = {}
    for case in case_inventory(name, template):
        cases.setdefault(case["index"], []).append(case)
    for leg in worker_legs(name, template):
        worker = {key: copy.deepcopy(value) for key, value in original.items() if key != "steps"}
        worker["timeout-minutes"] = 45
        worker.setdefault("outputs", {})["receipt_attempt"] = "${{ github.run_attempt }}"
        worker["steps"] = []
        for index, step in enumerate(original["steps"]):
            owned = [case for case in cases.get(index, []) if case["leg"] == leg]
            if index in cases and not owned:
                continue
            if name in LITEX_WORKERS and step.get("name") in LITEX_SETUP and leg not in LITEX_WORKERS[name]:
                continue
            case = owned[0] if owned else None
            if case and "builder" in case:
                kept = builder_leg_step(step, case)
            elif case and "litex" in case:
                kept = litex_leg_step(step, case)
            else:
                kept = copy.deepcopy(step)
            if case:
                if "id" in kept:
                    raise ValueError(name + ": gate already has an output identifier")
                kept["id"] = case["id"]
            if step.get("name") == INVENTORY_READER:
                from ci_suite_workflows import inventory_dependencies
                worker["steps"].append(inventory_dependencies())
            worker["steps"].append(kept)
        worker["steps"].extend(collection_steps(name, leg))
        source["jobs"][worker_id(name, leg)] = worker
    source["jobs"][CARRIERS[name]] = aggregate(name, template)
    return source



def builder_caches(name: str, workflow: dict) -> dict:
    """Remove the builders' shared caches from the LiteX workers, and the CPU metadata steps from every worker
    but the one that generates the metadata, after the install caches are added.

    Each builder and each LiteX worker must carry each of them exactly once first, so a renamed or a
    missing step is refused rather than left on a worker or lost from the one that needs it (#737)."""
    caches = BUILDER_CACHES.get(name)
    if caches is None:
        return workflow
    metadata = METADATA_STEPS[name]
    generator = metadata_worker(name)
    for leg in (*BUILDER_WORKERS[name], *LITEX_WORKERS[name]):
        job = workflow["jobs"][worker_id(name, leg)]
        names = [step.get("name") for step in job["steps"]]
        if sorted(found for found in names if found in caches) != sorted(caches):
            raise ValueError(worker_id(name, leg) + ": the builders' shared cache steps are missing or repeated")
        if sorted(found for found in names if found in metadata) != sorted(metadata):
            raise ValueError(worker_id(name, leg) + ": the CPU metadata steps are missing or repeated")
        if leg in LITEX_WORKERS[name]:
            job["steps"] = [step for step in job["steps"] if step.get("name") not in caches]
        if leg != generator:
            job["steps"] = [step for step in job["steps"] if step.get("name") not in metadata]
    return workflow


def metadata_worker(name: str) -> int:
    """The one builder worker whose leg generates the CPU metadata: the leg holding every elaboration gate."""
    from ci_builder_legs import ISOLATED, LEGS, REQUIRED
    legs = {ISOLATED.index(gate) if gate in ISOLATED else LEGS - 1 for gate in REQUIRED["--require-elaboration"]}
    if len(legs) != 1:
        raise ValueError(name + ": the elaboration gates span builder legs, so no one worker generates "
                         "the CPU metadata")
    return BUILDER_WORKERS[name][legs.pop()]


def generate(name: str, template: dict) -> dict:
    """Add runtime collection after deriving the unchanged gate schedule."""
    from ci_runtime_workflows import generate as runtime_workflows
    from ci_install_workflows import generate as install_workflows
    from ci_suite_workflows import check_inventory_dependencies
    result = runtime_workflows(name, builder_caches(name, install_workflows(gate_graph(name, template))))
    if name in TOOL_WORKFLOWS:
        from ci_suite_workflows import package_tool
        build, = (step for step in result["jobs"][FAST_TOOL_JOB]["steps"] if step.get("name") == YOSYS_BUILD_STEPS[1])
        if name == "rtl-fast":
            bind_fast_tool_key(result, packaging=[tool_check(build)])
        else:
            bind_fast_tool_key(result, (), [tool_check(build), *package_tool()])
    scala_deadline(name, template, result)
    check_inventory_dependencies(result)
    return result


def load_template(root: Path, name: str) -> dict:
    """Read the source inventory; the workflow contract also validates every original step."""
    value = yaml.safe_load(root.joinpath(TEMPLATES[name]).read_text())
    if not isinstance(value, dict):
        raise ValueError(name + ": template must be a mapping")
    return value


def rendered(name: str, value: dict) -> str:
    """Only this generator writes the derived hosted workflow."""
    if True in value:
        value["on"] = value.pop(True)
    return ("# Generated by scripts/ci_gate_workflows.py from " + TEMPLATES[name] + ".\n"
            + "# Edit the template and regenerate; original commands remain contract-checked.\n"
            + yaml.dump(value, Dumper=Dumper, sort_keys=False, width=100))


def main() -> int:
    """Regenerate, or fail when a checked-in generated workflow has drifted."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    failed = False
    workflows = {name: generate(name, load_template(args.root, name)) for name in TEMPLATES}
    require_one_tool_key(workflows)
    for name in TEMPLATES:
        target = args.root / ".github/workflows" / (name + ".yml")
        expected = rendered(name, workflows[name])
        if args.check:
            if target.read_text() != expected:
                print(str(target.relative_to(args.root)) + ": regenerate the gate jobs")
                failed = True
        else:
            target.write_text(expected)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
