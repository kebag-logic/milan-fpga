"""Per-step hosted windows of the named jobs over the measured runs.

Usage: python3 steps.py <hosted-dir> <job name>...
Prints, per job, every run's total and each step of at least 5 s, so a cache-miss rebuild shows as its own step.
"""
import datetime
import json
import sys
from pathlib import Path


def window(item: dict) -> float:
    stamp = datetime.datetime.fromisoformat
    return (stamp(item["completed_at"]) - stamp(item["started_at"])).total_seconds()


def main() -> int:
    hosted, wanted = Path(sys.argv[1]), set(sys.argv[2:])
    for path in sorted(hosted.glob("*-jobs.json")):
        for job in json.loads(path.read_text())["jobs"]:
            if job["name"] not in wanted or job["conclusion"] != "success":
                continue
            print(f"== {job['name']} run {job['run_id']}: {window(job):.0f} s")
            for step in job["steps"]:
                if step.get("started_at") and step.get("completed_at") and step["conclusion"] != "skipped":
                    if window(step) >= 5:
                        print(f"   {step['number']:2d} {step['name'][:72]:72s} {window(step):6.0f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
