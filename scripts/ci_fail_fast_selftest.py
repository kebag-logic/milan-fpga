#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Prove that a failed job cancels the head's other workflows without any job waiting on a runner, that a fork
requests no write, and that a failed or cancelled job turns the required check that needs it red."""

import contextlib
import copy
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import ci_fail_fast
from ci_fail_fast import API, FAILURES, READ_ATTEMPTS, cancel, retry_delay, same_repository, tail_failed, transient
from ci_gate_receipts import Collected, verify
from ci_gate_workflows import ROOT, generate, load_template
from ci_workflow_plan import expand_workflow
import yaml

WORKFLOWS = ("docs", "elaborate", "rtl", "rtl-fast")
REPOSITORY = "fixture/project"
EVENT = {"repository": {"full_name": REPOSITORY},
         "pull_request": {"head": {"sha": "a" * 40, "repo": {"full_name": REPOSITORY}}}}
#: The write-token job's condition and permissions, spelled out here: the generator's own text would agree with any
#: change to it. A fork's event never satisfies the condition.
WRITE_JOB_IF = ("${{ always() && (github.event_name == 'push' || (github.event_name == 'pull_request' && "
                "github.event.pull_request.head.repo.full_name == github.repository)) }}")
WRITE_JOB_PERMISSIONS = {"contents": "read", "actions": "write"}
#: When the fixture's event started its runs, and when a later request started others.
FIRST, LATER = "2026-01-01T06:00:00Z", "2026-01-01T06:05:00Z"
#: The orchestration jobs, which no verdict may depend on.
ORCHESTRATION = {"ci-manifest", "ci-cancel-tail"}
#: Each required check that aggregates jobs: its workflow, and the step that reads their results.
VERDICTS = {"docs-check": ("docs", "Require every gate exactly once"),
            "elaborate": ("elaborate", "Require every gate exactly once"),
            "rtl-fast": ("rtl-fast", "Require every applicable fast gate to pass"),
            "verilator-suites": ("rtl", "Require every case union to succeed"),
            "yosys-portability": ("rtl", "Require every Yosys worker to pass")}
#: The required checks that are one job each: nothing is needed, so their own steps are the verdict.
STANDALONE = ("wire-accountability", "docs-check-no-git")
#: rtl-fast's jobs that run on every change, so no scope excuses a skip of them.
ALWAYS_RUN = {"changes", "bdd-conformance"}
#: The full workflow's aggregates run unless its gate succeeded and published that no worker runs.
FULL_VERDICT_IF = ("${{ always() && (needs.full-ci-gate.result != 'success' || "
                   "needs.full-ci-gate.outputs.run_full != 'false') }}")
#: yosys-portability's other needs: a failed gate skips the workers it reads, and verilator-suites, needed for
#: order, is a required check itself.
UNREAD = {"yosys-portability": {"full-ci-gate", "verilator-suites"}}


def read_controls() -> None:
    """Rate limits and transport errors are bounded read failures; a refused request is never retried."""
    for error in (HTTPError("fixture", 403, "limited", {"Retry-After": "240"}, None),
                  HTTPError("fixture", 429, "limited", {"X-RateLimit-Remaining": "0",
                            "X-RateLimit-Reset": "1300"}, None),
                  HTTPError("fixture", 502, "unavailable", {}, None), TimeoutError("timeout"),
                  URLError("connection refused")):
        with patch("ci_fail_fast.urlopen", side_effect=error) as opened, \
                patch("ci_fail_fast.time.sleep") as sleep, patch("ci_fail_fast.time.time", return_value=1000):
            assert transient(raised(lambda: API(REPOSITORY, "fixture").pages("jobs", "jobs")))
        assert 1 < opened.call_count <= READ_ATTEMPTS
        assert all(call.args[0].method == "GET" for call in opened.call_args_list)
        assert sleep.call_count == opened.call_count - 1
        if isinstance(error, HTTPError) and error.code in (403, 429):
            assert sleep.call_args_list[0].args[0] >= {403: 240, 429: 301}[error.code]
    for code in (400, 401, 404):
        with patch("ci_fail_fast.urlopen", side_effect=HTTPError("fixture", code, "refused", {}, None)) as opened, \
                patch("ci_fail_fast.time.sleep") as sleep:
            assert not transient(raised(lambda: API(REPOSITORY, "fixture").pages("jobs", "jobs")))
        assert opened.call_count == 1 and sleep.call_count == 0
    with patch("ci_fail_fast.time.time", return_value=0):
        assert retry_delay({"Retry-After": "Thu, 01 Jan 1970 00:05:00 GMT"}, 0) == 300
    response = io.BytesIO(b'{"jobs": []}')
    response.headers = {}
    with patch("ci_fail_fast.urlopen", side_effect=[TimeoutError("once"), response]), \
            patch("ci_fail_fast.time.sleep"):
        assert API(REPOSITORY, "fixture").pages("jobs", "jobs") == []
    print("Read controls: 403, 429, 502, timeout, transport, bounded retries and recovery PASS; "
          "400, 401 and 404 are not retried")


def raised(action: object) -> OSError:
    """The read error an exhausted or refused request ends with."""
    try:
        action()
    except OSError as exc:
        return exc
    raise AssertionError("the planted read error was swallowed")


class FixtureAPI:
    """Record every requested read and write, without network or credentials."""

    def __init__(self, runs: list[dict]) -> None:
        self.runs = runs
        self.requests = []

    def pages(self, path: str, field: str) -> list[dict]:
        """A read is observable too: forbidden events must never reach it."""
        self.requests.append(("GET", path))
        assert field == "workflow_runs"
        return self.runs

    def request(self, path: str, method: str = "GET") -> dict:
        """Retain the exact cancellation order."""
        self.requests.append((method, path))
        return {}

    def cancelled(self) -> list[str]:
        """The writes alone."""
        return [path for method, path in self.requests if method == "POST"]


def workflow_run(number: int, name: str, start: str = FIRST, **fields: object) -> dict:
    """One active run at the fixture's head, as the API lists it."""
    return {"id": number, "head_sha": "a" * 40, "path": ".github/workflows/" + name + ".yml", "event": "pull_request",
            "status": "in_progress", "run_attempt": 1, "created_at": start, "run_started_at": start,
            "head_repository": {"full_name": REPOSITORY}, **fields}


def sibling_runs() -> list[dict]:
    """The four runs one event starts; run 1 is the caller's own."""
    return [workflow_run(index, name) for index, name in enumerate(("docs", "rtl", "elaborate", "rtl-fast"), 1)]


def tail(needs: dict, act: str = "false") -> list[str]:
    """Run the cancellation job's own command on one needs context; any wait is an error."""
    api = FixtureAPI(sibling_runs())
    with tempfile.TemporaryDirectory(prefix="ci-tail-") as directory:
        event = Path(directory) / "event.json"
        event.write_text(json.dumps(EVENT))
        environment = {"ACT": act, "GITHUB_EVENT_PATH": str(event), "GITHUB_EVENT_NAME": "pull_request",
                       "GITHUB_REPOSITORY": REPOSITORY, "GITHUB_RUN_ID": "1", "GITHUB_SHA": "c" * 40,
                       "GH_TOKEN": "fixture", "CI_TAIL_NEEDS": json.dumps(needs)}
        with patch.dict(os.environ, environment), patch.object(ci_fail_fast, "API", return_value=api), \
                patch("ci_fail_fast.time.sleep", side_effect=AssertionError("the cancellation job waited")), \
                contextlib.redirect_stdout(io.StringIO()):
            assert ci_fail_fast.main() == 0
    if not api.cancelled():
        assert not api.requests, "a run with nothing to cancel still called the API"
    return api.cancelled()


def graph_controls() -> None:
    """In each generated workflow the one job with write permission needs every other job, so it holds no runner
    while they run, and any of them failing cancels the other workflows."""
    siblings = ["runs/2/cancel", "runs/3/cancel", "runs/4/cancel"]
    for name in WORKFLOWS:
        workflow = generate(name, load_template(ROOT, name))
        expand_workflow(".github/workflows/" + name + ".yml", yaml.safe_dump(workflow))
        jobs = workflow["jobs"]
        assert [job for job, body in jobs.items() if "write" in (body.get("permissions") or {}).values()] == [
            "ci-cancel-tail"], name
        guard = jobs["ci-cancel-tail"]
        others = set(jobs) - {"ci-cancel-tail"}
        assert set(guard["needs"]) == others and len(guard["needs"]) == len(others), name
        assert guard["if"] == WRITE_JOB_IF and guard["permissions"] == WRITE_JOB_PERMISSIONS, name
        assert not any("ci-cancel-tail" in body.get("needs", []) for body in jobs.values())
        assert [step["run"] for step in guard["steps"] if "ci_fail_fast.py" in step.get("run", "")] == [
            "python3 scripts/ci_fail_fast.py\n"]
        passed = {job: {"result": "success", "outputs": {}} for job in guard["needs"]}
        assert tail(passed) == [] and tail({**passed, guard["needs"][0]: {"result": "skipped", "outputs": {}}}) == []
        for job in guard["needs"]:
            for result in ("failure", "cancelled"):
                assert tail({**passed, job: {"result": result, "outputs": {}}}) == siblings, (name, job, result)
        first = guard["needs"][0]
        claimed = {"result": "failure", "outputs": {"observer_only_error": "true"}}
        assert tail({**passed, "ci-manifest": claimed}) == []
        assert tail({**passed, first: claimed}) == siblings, "only the collector can report an observer error"
        assert tail({**passed, first: {"result": "failure"}}, act="true") == []
        print(f"{name}: one write job needs the other {len(others)}; each one's failure or cancellation cancels the "
              "sibling workflows PASS")
    assert all(tail_failed({"any": {"result": result}}) for result in FAILURES)


def expression(text: str, needs: dict) -> str:
    """Render the needs expressions a verdict step's environment uses."""
    def value(match: re.Match[str]) -> str:
        """Refuse any expression this control does not model."""
        inner = match.group(1)
        if inner == "toJSON(needs)":
            return json.dumps(needs)
        job = re.fullmatch(r"needs\.([a-z0-9_-]+)\.(?:result|outputs\.([a-z_]+))", inner)
        assert job, "unmodelled expression " + inner
        row = needs[job.group(1)]
        return row["outputs"].get(job.group(2), "") if job.group(2) else row["result"]
    return re.sub(r"\$\{\{\s*(.*?)\s*\}\}", value, text)


def refusal(name: str, step: dict, needs: dict) -> str:
    """Why a generated verdict step refuses these needed jobs' results, or nothing when it accepts them."""
    env = {key: expression(text, needs) for key, text in step["env"].items()}
    if set(env) != {"CI_GATE_NEEDS"}:
        ran = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=ROOT, capture_output=True, text=True, check=False,
                             env={**os.environ, "GITHUB_SHA": "a" * 40, **env})
        return ran.stdout + ran.stderr if ran.returncode else ""
    # This step verifies the needed jobs, then their receipts. With none supplied, jobs it accepts leave that refusal.
    assert step["run"].startswith(f"python3 scripts/ci_gate_receipts.py verify --workflow {name} "), step["run"]
    try:
        verify(name, load_template(ROOT, name), ("a" * 40, "b" * 40), "c" * 64, Collected([], [], None),
               json.loads(env["CI_GATE_NEEDS"]))
    except ValueError as exc:
        return "" if str(exc) == "missing, duplicate or extra gate leg" else str(exc)
    raise AssertionError(name + ": accepted a run with no receipt")


def required_check_controls() -> None:
    """Run each required check's own generated verdict step: it accepts the needed jobs when all succeeded, and is
    red when any one it reads failed or was cancelled. No required check needs an orchestration job."""
    graphs = {name: generate(name, load_template(ROOT, name))["jobs"] for name in WORKFLOWS}
    for check in STANDALONE:
        job = graphs["docs"][check]
        assert not {"needs", "if", "name", "continue-on-error"} & set(job), check
        assert not any("continue-on-error" in step for step in job["steps"]), check
        print(check + ": required check stands alone PASS")
    for check, (name, title) in VERDICTS.items():
        job = graphs[name][check]
        assert job.get("name", check) == check and "continue-on-error" not in job
        assert job["if"].startswith("${{ always()") and not ORCHESTRATION & set(job["needs"]), check
        [step] = [step for step in job["steps"] if step.get("name") == title]
        assert step.get("if", "${{ always() }}") == "${{ always() }}" and "continue-on-error" not in step
        passed = {needed: {"result": "success", "outputs": {"rtl": "true"} if needed == "changes" else {}}
                  for needed in job["needs"]}
        assert refusal(name, step, passed) == "", check
        read = [needed for needed in job["needs"] if needed not in UNREAD.get(check, set())]
        for needed in read:
            for result in ("failure", "cancelled"):
                changed = {**passed, needed: {"result": result, "outputs": {}}}
                assert refusal(name, step, changed), (check, needed, result)
        if check in UNREAD:
            assert refusal(name, step, {**passed, read[0]: {"result": "skipped", "outputs": {}}}), check
        print(f"{check}: red for a failed and for a cancelled result of each of {len(read)} needed job(s) PASS")


def fast_scope_controls() -> None:
    """rtl-fast excuses a skipped job only by a published docs-only answer, and never the selector or a job that
    runs on every change. A draft has no answer of its own there: it runs every fast gate."""
    jobs = generate("rtl-fast", load_template(ROOT, "rtl-fast"))["jobs"]
    [step] = [step for step in jobs["rtl-fast"]["steps"] if step.get("name") == VERDICTS["rtl-fast"][1]]
    needed = jobs["rtl-fast"]["needs"]
    assert {job for job in needed if "if" not in jobs[job]} == ALWAYS_RUN
    assert {jobs[job].get("if") for job in needed} == {None, "${{ needs.changes.outputs.rtl == 'true' }}"}
    assert jobs["changes"]["outputs"] == {"rtl": "${{ steps.scope.outputs.rtl }}"}
    assert "draft" not in json.dumps(jobs["changes"]).lower(), "the fast selector reads the draft state"

    def red(scope: str | None, skipped: set[str], **results: str) -> bool:
        """Whether the verdict refuses: every job succeeded but for the skipped and the named results."""
        needs = {job: {"result": "skipped" if job in skipped else "success", "outputs": {}} for job in needed}
        needs["changes"]["outputs"] = {} if scope is None else {"rtl": scope}
        for job, result in results.items():
            needs[job]["result"] = result
        return bool(refusal("rtl-fast", step, needs))

    gated = set(needed) - ALWAYS_RUN
    assert not red("true", set()), "an RTL change, draft or not, with every gate passed"
    for job in needed:
        assert red("true", {job}), "unexpected skip of " + job
    assert not red("false", gated), "a docs-only change"
    for job in ALWAYS_RUN:
        assert red("false", gated | {job}), "docs-only excused a skipped " + job
    for job in needed:
        for result in ("failure", "cancelled"):
            assert red("false", gated - {job}, **{job: result}), (job, result)
    for scope in (None, "", "False", "false ", "0", "docs-only"):
        assert red(scope, gated) and red(scope, set()), f"scope {scope!r}"
    for scope in ("true", "false", None):
        assert red(scope, gated, changes="failure"), "a failed pre-gate with its consumers skipped"
    print(f"rtl-fast: each of {len(needed)} unexpected skips, a missing or invalid scope and a failed pre-gate are "
          "red; a docs-only run and a draft's full run are green PASS")


def full_scope_controls() -> None:
    """The full workflow's aggregates may be skipped only after its gate succeeded and published run_full=false, its
    answer for a draft and for a docs-only change. Otherwise they run, and refuse skipped workers."""
    jobs = generate("rtl", load_template(ROOT, "rtl"))["jobs"]
    decide, = [step["run"] for step in jobs["full-ci-gate"]["steps"] if step.get("id") == "gate"]
    a = decide.index("run_full=false\n")
    decision = decide[a:decide.index('echo "rtl=$rtl"', a)]

    def published(draft: str, rtl: str) -> str:
        """The gate's own decision lines for one pull request."""
        ran = subprocess.run(["bash", "-euo", "pipefail", "-c", decision + 'printf %s "$run_full"'], check=True,
                             capture_output=True, text=True, env={**os.environ, "PR_DRAFT": draft, "rtl": rtl})
        return ran.stdout

    assert [published(*pull) for pull in (("true", "true"), ("false", "false"), ("false", "true"), ("", "true"))] == [
        "false", "false", "true", "false"]
    for check in ("verilator-suites", "yosys-portability"):
        job = jobs[check]
        assert job["if"] == FULL_VERDICT_IF, check

        def runs(gate: str, run_full: str) -> bool:
            """The pinned condition's value for one gate result and published answer."""
            return gate != "success" or run_full != "false"

        assert not runs("success", published("true", "true")) and not runs("success", published("false", "false"))
        [step] = [step for step in job["steps"] if step.get("name") == VERDICTS[check][1]]
        workers = {needed: {"result": "skipped", "outputs": {}} for needed in job["needs"]}
        for gate, run_full in (("success", "true"), ("success", ""), ("failure", ""), ("cancelled", ""),
                               ("failure", "false")):
            needs = {**workers, "full-ci-gate": {"result": gate, "outputs": {"run_full": run_full}}}
            assert runs(gate, run_full) and refusal("rtl", step, needs), (check, gate, run_full)
        print(check + ": skipped only by a successful draft or docs-only decision; other skipped workers are red PASS")


def target_controls() -> None:
    """A failure stops its own event's other runs alone: nothing started later, dispatched, scheduled or replaced."""
    def stopped(*extra: dict, caller: int = 1) -> list[int]:
        """What the caller cancels beside the four runs of its event."""
        api = FixtureAPI([*sibling_runs(), *extra])
        assert api.runs and cancel(api, EVENT, "pull_request", REPOSITORY, caller, "a" * 40) is not None
        return [int(path.split("/")[1]) for path in api.cancelled()]

    assert stopped() == [2, 3, 4] and stopped(caller=4) == [1, 2, 3], "run IDs do not order one event's runs"
    assert stopped(workflow_run(8, "rtl", LATER), workflow_run(9, "rtl-fast", LATER)) == [2, 3, 4], "newer runs"
    for event, status in (("workflow_dispatch", "in_progress"), ("schedule", "queued"), ("push", "in_progress")):
        assert stopped(workflow_run(8, "rtl", event=event, status=status)) == [2, 3, 4], event
    rerun = [workflow_run(1, "docs", LATER, run_attempt=2, created_at=FIRST), *sibling_runs()[1:]]
    api = FixtureAPI(rerun)
    assert cancel(api, EVENT, "pull_request", REPOSITORY, 4, "a" * 40) == [2, 3], "a re-run started later"
    replaced = [workflow_run(8, "rtl", LATER), workflow_run(9, "rtl-fast", LATER)]
    assert stopped(*replaced, caller=4) == [] and stopped(*replaced, caller=2) == [], "a replaced run stops nothing"
    assert stopped(workflow_run(9, "rtl-fast", LATER, head_sha="b" * 40), caller=4) == [1, 2, 3], "a newer commit"
    for listed in (sibling_runs()[1:], [*sibling_runs(), sibling_runs()[0]]):
        api = FixtureAPI(listed)
        try:
            cancel(api, EVENT, "pull_request", REPOSITORY, 1, "a" * 40)
        except ValueError:
            assert not api.cancelled()
        else:
            raise AssertionError("cancelled without dating the caller")
    print("Targets: the event's other runs; never a newer run, a later re-run, a dispatched or scheduled run, nor "
          "any run once this one was replaced at its head PASS")


def cancellation_controls() -> None:
    """Select the same-head siblings alone, survive one that ends first, and refuse a fork before any request."""
    runs = sibling_runs()
    for field, value in (("head_sha", "b" * 40), ("path", ".github/workflows/other.yml"),
                         ("status", "completed"), ("head_repository", {"full_name": "fork/project"}),
                         ("head_repository", None)):
        excluded = copy.deepcopy(runs[1])
        excluded.update(id=len(runs) + 1)
        excluded[field] = value
        runs.append(excluded)
    api = FixtureAPI(runs)
    assert cancel(api, EVENT, "pull_request", REPOSITORY, 1, "a" * 40) == [2, 3, 4]
    assert api.cancelled() == [f"runs/{number}/cancel" for number in (2, 3, 4)]

    class RacingAPI(FixtureAPI):
        """The first sibling finishes after listing but before cancellation."""

        def request(self, path: str, method: str = "GET") -> dict:
            """Retain all writes even when one target has already completed."""
            self.requests.append((method, path))
            if path == "runs/2/cancel":
                raise HTTPError(path, 409, "already completed", {}, None)
            return {"status": "completed"}

    racing = RacingAPI(runs)
    assert cancel(racing, EVENT, "pull_request", REPOSITORY, 1, "a" * 40) == [2, 3, 4]
    assert racing.cancelled() == [f"runs/{number}/cancel" for number in (2, 3, 4)]
    assert same_repository(EVENT, "push", REPOSITORY) and same_repository(EVENT, "pull_request", REPOSITORY)
    fork = copy.deepcopy(EVENT)
    fork["pull_request"]["head"]["repo"]["full_name"] = "fork/project"
    for context, kind in ((fork, "pull_request"), (EVENT, "workflow_run")):
        api = FixtureAPI([])
        try:
            cancel(api, context, kind, REPOSITORY, 1, "a" * 40)
        except ValueError:
            assert api.requests == []
        else:
            raise AssertionError("unauthorized event requested writes")


def main() -> int:
    """Exercise the production reads, graph, verdicts and writes with adverse contexts."""
    read_controls()
    graph_controls()
    required_check_controls()
    fast_scope_controls()
    full_scope_controls()
    target_controls()
    cancellation_controls()
    print("fail-fast controls: no waiting job, required checks, sibling selection, fork zero-write PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
