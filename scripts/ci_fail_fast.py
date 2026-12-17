#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Cancel a failed head's other workflows once this workflow's last job has ended.

The workflow's cancellation job needs every other job, so it holds no runner
until all of them have ended, and their results arrive as its `needs` context:
nothing here polls. Fork events never enter that write-token job. The same
check is repeated here before any API operation. Local replay has its own
process-group supervisor.
"""

from __future__ import annotations

from datetime import datetime
from email.utils import parsedate_to_datetime
import json
import os
from pathlib import Path
import time
from urllib.parse import urlencode
from urllib.error import HTTPError
from urllib.request import Request, urlopen

WORKFLOWS = {".github/workflows/" + name + ".yml" for name in ("docs", "elaborate", "rtl", "rtl-fast")}
RETRY_SECONDS = 120
READ_ATTEMPTS = 4
RETRY_BUDGET_SECONDS = 600
FAILURES = ("failure", "cancelled", "timed_out", "action_required")


def retry_delay(headers: dict, attempt: int) -> float:
    """Respect both rate-limit clocks, including an HTTP-date Retry-After."""
    delay = min(RETRY_SECONDS * 2 ** attempt, RETRY_BUDGET_SECONDS)
    values = {key.lower(): value for key, value in headers.items()}
    retry = values.get("retry-after")
    if retry:
        try:
            after = float(retry)
        except ValueError:
            after = parsedate_to_datetime(retry).timestamp() - time.time()
        delay = max(delay, after)
    if values.get("x-ratelimit-remaining") == "0":
        delay = max(delay, float(values["x-ratelimit-reset"]) - time.time() + 1)
    return delay


def transient(error: OSError) -> bool:
    """The ruled observer-only reads: 403, 429, 5xx, timeouts and exhausted transport retries."""
    return not isinstance(error, HTTPError) or error.code in (403, 429) or 500 <= error.code < 600


def same_repository(event: dict, event_name: str, repository: str) -> bool:
    """Only pushes and PR heads belonging to this repository authorize writes."""
    if event.get("repository", {}).get("full_name") != repository:
        return False
    if event_name == "push":
        return True
    return (event_name == "pull_request"
            and event.get("pull_request", {}).get("head", {}).get("repo", {}).get("full_name") == repository)


class API:
    """Use the job token only for this repository's Actions endpoints."""

    def __init__(self, repository: str, token: str, read_budget: float | None = None) -> None:
        self.root = "https://api.github.com/repos/" + repository + "/actions/"
        self.token = token
        self.next_read = 0.0
        self.read_deadline = None if read_budget is None else time.monotonic() + read_budget

    def request(self, path: str, method: str = "GET") -> dict:
        """Return one bounded API response without logging authentication material."""
        request = Request(self.root + path, method=method,
                          headers={"Authorization": "Bearer " + self.token,
                                   "Accept": "application/vnd.github+json",
                                   "X-GitHub-Api-Version": "2022-11-28"})
        deadline = time.monotonic() + RETRY_BUDGET_SECONDS
        if method == "GET" and self.read_deadline is not None:
            deadline = min(deadline, self.read_deadline)
        for attempt in range(READ_ATTEMPTS):
            if method == "GET" and self.next_read > time.time():
                delay = self.next_read - time.time()
                if time.monotonic() + delay > deadline:
                    raise TimeoutError("observer rate-limit wait exceeds retry budget")
                time.sleep(delay)
            try:
                remaining = deadline - time.monotonic()
                if method == "GET" and remaining <= 0:
                    raise TimeoutError("observer read budget exhausted")
                with urlopen(request, timeout=min(30, remaining) if method == "GET" else 30) as response:
                    data = response.read()
                    if response.headers.get("X-RateLimit-Remaining") == "0":
                        self.next_read = float(response.headers["X-RateLimit-Reset"]) + 1
                return json.loads(data) if data else {}
            except (OSError, TimeoutError) as exc:
                if method != "GET" or not transient(exc) or attempt == READ_ATTEMPTS - 1:
                    raise
                headers = exc.headers if isinstance(exc, HTTPError) else {}
                delay = retry_delay(headers, attempt)
                if time.monotonic() + delay > deadline:
                    raise
                time.sleep(delay)
        raise RuntimeError("unreachable retry state")

    def pages(self, path: str, field: str) -> list[dict]:
        """No job or sibling run disappears at the first page boundary."""
        rows = []
        for page in range(1, 101):
            joiner = "&" if "?" in path else "?"
            batch = self.request(path + joiner + f"per_page=100&page={page}")[field]
            rows.extend(batch)
            if len(batch) < 100:
                return rows
        raise ValueError("Actions API exceeds bounded pagination")


def observer_error(error: Exception) -> None:
    """Publish unavailable observation without creating a failed job conclusion."""
    if os.environ.get("GITHUB_OUTPUT"):
        with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
            output.write("observer_error=true\n")
    print("Observer unavailable: " + type(error).__name__)


def tail_failed(needs: dict) -> bool:
    """Ignore only the collector's explicitly identified observer error, never another job's failure."""
    return any(row.get("result") in FAILURES and not (
        job == "ci-manifest" and row.get("outputs", {}).get("observer_only_error") == "true")
        for job, row in needs.items())


def started(run: dict) -> datetime:
    """When the run's current attempt started. A re-run keeps its ID and creation time, so neither dates it."""
    return datetime.fromisoformat(run["run_started_at"])


def targets(runs: list[dict], run_id: int, event_name: str, repository: str, head: str) -> list[int]:
    """The active runs a failure of this run may stop: the other workflows' runs of the same event kind at the same
    head, none started after this one. A manual dispatch or a scheduled physical run is another event kind, and a
    run or a re-run started later answers a newer request. When a newer run of this workflow replaced this one at
    the same head, its cancelled jobs say nothing about that head, so there are none."""
    own = [run for run in runs if run["id"] == run_id]
    if len(own) != 1:
        raise ValueError("this run is not listed once, so no other run can be dated against it")
    start, workflow = started(own[0]), own[0]["path"].split("@")[0]
    others = [(run["path"].split("@")[0], run) for run in runs
              if run["id"] != run_id and run["head_sha"] == head and run["event"] == event_name
              and (run.get("head_repository") or {}).get("full_name") == repository]
    if any(path == workflow and started(run) > start for path, run in others):
        return []
    return sorted({run["id"] for path, run in others
                   if path in WORKFLOWS - {workflow} and started(run) <= start and run["status"] != "completed"})


def cancel(api: API, event: dict, event_name: str, repository: str, run_id: int, head: str) -> list[int]:
    """Cancel the runs this one's failure may stop (targets). This run has no other job left to stop, and cancelling
    it would only report a failed run as cancelled."""
    if not same_repository(event, event_name, repository):
        raise ValueError("fork or unsupported event cannot request Actions writes")
    runs = api.pages("runs?" + urlencode({"head_sha": head}), "workflow_runs")
    selected = targets(runs, run_id, event_name, repository, head)
    errors = []
    for target in selected:
        try:
            api.request(f"runs/{target}/cancel", "POST")
        except HTTPError as exc:
            # The sibling, or its own cancellation job, can finish cancellation between listing and POST.
            # Never let that race prevent requests for the remaining siblings.
            completed = False
            if exc.code == 409:
                try:
                    completed = api.request(f"runs/{target}").get("status") == "completed"
                except OSError:
                    pass
            if not completed:
                errors.append(f"{target}: HTTP {exc.code}")
        except OSError as exc:
            errors.append(f"{target}: {type(exc).__name__}")
    if errors:
        raise ValueError("cancellation requests failed: " + ", ".join(errors))
    return selected


def main() -> int:
    """Read the ended jobs' results; only a confirmed failure requests a write."""
    if os.environ.get("ACT", "").lower() == "true":
        print("Local supervisor owns first-failure cancellation")
        return 0
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    repository = os.environ["GITHUB_REPOSITORY"]
    event_name = os.environ["GITHUB_EVENT_NAME"]
    if not same_repository(event, event_name, repository):
        raise ValueError("event cannot enter the write-token cancellation job")
    if not tail_failed(json.loads(os.environ["CI_TAIL_NEEDS"])):
        print("No confirmed job failure; no cancellation requested")
        return 0
    head = event["pull_request"]["head"]["sha"] if event_name == "pull_request" else os.environ["GITHUB_SHA"]
    print("Cancelled runs:", cancel(API(repository, os.environ["GH_TOKEN"]), event, event_name, repository,
                                    int(os.environ["GITHUB_RUN_ID"]), head))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
