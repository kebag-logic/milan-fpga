"""Project each elaborate LiteX worker's hosted window after the #1008 re-deal of the LiteX legs.
Usage: python3 project_litex.py <hosted-dir>. For each run, a worker's projection is its measured window, less its
old leg step, plus its new leg's largest member seconds (scripts/ci_litex_legs.py after the re-deal)."""
import datetime, json, sys
from pathlib import Path
NEW = {"elaborate-gates-2": 500, "elaborate-gates-3": 506, "elaborate-gates-4": 524}
stamp = datetime.datetime.fromisoformat
span = lambda x: (stamp(x["completed_at"]) - stamp(x["started_at"])).total_seconds()
print("run\tworker\tmeasured_s\told_leg_s\tnew_leg_s\tprojected_s\tprojected_x1.41_s")
for path in sorted(Path(sys.argv[1]).glob("*-jobs.json")):
    for job in json.loads(path.read_text())["jobs"]:
        if job["name"] in NEW and job["conclusion"] == "success":
            leg = next(s for s in job["steps"] if s["name"].startswith("Standalone LiteX simulation aggregate"))
            new = span(job) - span(leg) + NEW[job["name"]]
            print(f"{job['run_id']}\t{job['name']}\t{span(job):.0f}\t{span(leg):.0f}\t{NEW[job['name']]}\t{new:.0f}\t{new*1.41:.0f}")
