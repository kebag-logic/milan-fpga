"""Hosted job windows of every run whose head contains a base commit (read-only gh api).

Usage: python3 measure_hosted.py <ISO cut-off> <base commit> <lane checkout> <out-dir>
Every run created after the cut-off is read, whatever its conclusion; only its successful jobs count, and only
when the run's head contains <base commit> in <lane checkout> (git merge-base --is-ancestor).
Writes <out-dir>/<workflow>-runs.json, <run>-jobs.json, durations.tsv (per job: n, mean, max, max x1.41, slowest
run) and minutes.tsv (mean runner-minutes per run, watchers included). Jobs on self-hosted runners and skipped jobs
are left out, as in the round-4 measurement.
"""
import collections
import datetime
import json
import statistics
import subprocess
import sys
from pathlib import Path

REPO = "repos/kebag-logic/milan-fpga"
WORKFLOWS = {"rtl-fast": 339150340, "rtl-full": 320750503, "elaborate": 339283801, "docs": 320168027}
FACTOR = 1.41


def api(endpoint: str, out: Path) -> dict:
    """One read-only API call, kept as a receipt."""
    data = subprocess.check_output(["gh", "api", endpoint], text=True)
    out.write_text(data)
    return json.loads(data)


def contains(lane: str, head: str, base: str) -> bool:
    """Is `base` an ancestor of `head`? An unknown head (not fetched) counts as no."""
    return subprocess.run(["git", "-C", lane, "merge-base", "--is-ancestor", base, head],
                          capture_output=True).returncode == 0


def seconds(job: dict) -> float:
    stamp = datetime.datetime.fromisoformat
    return (stamp(job["completed_at"]) - stamp(job["started_at"])).total_seconds()


def main() -> int:
    cutoff, base, lane, out = datetime.datetime.fromisoformat(sys.argv[1]), sys.argv[2], sys.argv[3], Path(sys.argv[4])
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, wid in WORKFLOWS.items():
        runs = api(f"{REPO}/actions/workflows/{wid}/runs?per_page=60",
                   out / f"{name}-runs.json")["workflow_runs"]
        runs = [r for r in runs if datetime.datetime.fromisoformat(r["created_at"]) > cutoff
                and contains(lane, r["head_sha"], base)]
        for run in runs:
            jobs = api(f"{REPO}/actions/runs/{run['id']}/jobs?per_page=100", out / f"{run['id']}-jobs.json")
            assert jobs["total_count"] <= 100, run["id"]
            for job in jobs["jobs"]:
                if job["conclusion"] != "success" or "self-hosted" in job["labels"]:
                    continue
                rows.append(dict(workflow=name, run=run["id"], sha=run["head_sha"], event=run["event"],
                                 branch=run["head_branch"], name=job["name"], seconds=seconds(job)))
        print(name, len(runs), "runs", flush=True)
    (out / "durations.json").write_text(json.dumps(rows, indent=1) + "\n")
    groups = collections.defaultdict(list)
    for row in rows:
        groups[(row["workflow"], row["name"])].append(row)
    lines = ["workflow\tjob\tn\tmean_s\tmax_s\tmax_x1.41_s\tslowest_run"]
    for (workflow, job), members in sorted(groups.items()):
        values = [m["seconds"] for m in members]
        slowest = max(members, key=lambda m: m["seconds"])
        lines.append(f"{workflow}\t{job}\t{len(values)}\t{statistics.mean(values):.0f}\t{max(values):.0f}\t"
                     f"{max(values) * FACTOR:.0f}\t{slowest['run']}")
    (out / "durations.tsv").write_text("\n".join(lines) + "\n")
    minutes = ["workflow\truns\tmean_runner_minutes"]
    for name in WORKFLOWS:
        totals = collections.defaultdict(float)
        for row in rows:
            if row["workflow"] == name:
                totals[row["run"]] += row["seconds"] / 60
        if totals:
            minutes.append(f"{name}\t{len(totals)}\t{statistics.mean(totals.values()):.1f}")
    (out / "minutes.tsv").write_text("\n".join(minutes) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
