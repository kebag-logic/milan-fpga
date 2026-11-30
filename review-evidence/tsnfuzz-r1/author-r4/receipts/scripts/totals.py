"""Scratch (not committed): per-configuration totals of the round-2 campaign.

Usage: python3 -I totals.py CAMPAIGN_DIR
Reads every job log under CAMPAIGN_DIR/{tsn,lwsrp}/logs (appended runs are
split on their '=== ' headers) and CAMPAIGN_DIR/status.txt (one exit status
per job), and prints jobs, executions and exit statuses per configuration.
"""
import collections
import pathlib
import re
import sys

root = pathlib.Path(sys.argv[1])
runs = collections.Counter()
jobs = collections.Counter()
for repo in ("tsn", "lwsrp"):
    for log in sorted((root / repo / "logs").glob("*.log")):
        name = repo + ":" + log.stem.rsplit("-", 1)[0]
        for part in re.split(r"^=== ", log.read_text(errors="replace"), flags=re.M)[1:]:
            done = re.findall(r"^Done (\d+) runs", part, re.M)
            counts = [int(c) for c in re.findall(r"^#(\d+)\s", part, re.M)]
            runs[name] += int(done[-1]) if done else (max(counts) if counts else 0)
            jobs[name] += 1
status = collections.defaultdict(collections.Counter)
for line in (root / "status.txt").read_text().splitlines():
    parts = line.split()
    status[parts[1]][parts[-1]] += 1
print("# configuration                 runs  executions  exit statuses (status.txt)")
for name in sorted(jobs):
    key = name.split(":", 1)[1]
    print(f"{name:30s} {jobs[name]:4d} {runs[name]:11d}  {dict(status.get(key, {}))}")
print(f"TOTAL executions {sum(runs.values())}")
