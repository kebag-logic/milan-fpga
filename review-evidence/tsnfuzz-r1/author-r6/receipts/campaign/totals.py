"""Scratch (not committed): per-configuration totals of the round-6 campaign.

Usage: python3 -I totals.py CAMPAIGN_DIR
Reads every job log under CAMPAIGN_DIR/{tsn,lwsrp}/logs except the seed-1
warm-up logs (one-second jobs that built each FUZZ_WORK before the start),
splits appended runs on their '=== ' headers, and prints jobs, executions and
the exit statuses from CAMPAIGN_DIR/status.txt per configuration.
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
        stem, seed = log.stem.rsplit("-", 1)
        if seed == "1":
            continue
        for part in re.split(r"^=== ", log.read_text(errors="replace"), flags=re.M)[1:]:
            done = re.findall(r"^Done (\d+) runs", part, re.M)
            counts = [int(c) for c in re.findall(r"^#(\d+)\s", part, re.M)]
            runs[repo + ":" + stem] += int(done[-1]) if done else (max(counts) if counts else 0)
            jobs[repo + ":" + stem] += 1
status = collections.defaultdict(collections.Counter)
for line in (root / "status.txt").read_text().splitlines():
    parts = line.split()
    status[parts[1]][parts[-1]] += 1
print("# configuration                 jobs  executions  exit statuses (status.txt)")
for name in sorted(jobs):
    print(f"{name:30s} {jobs[name]:4d} {runs[name]:11d}  {dict(status.get(name.split(':', 1)[1], {}))}")
for repo in ("tsn", "lwsrp"):
    print(f"{repo} executions {sum(v for k, v in runs.items() if k.startswith(repo + ':'))}")
print(f"TOTAL executions {sum(runs.values())}")
