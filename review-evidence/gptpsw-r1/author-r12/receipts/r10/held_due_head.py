#!/usr/bin/env python3
"""held_due_head.py REPO ROOT LOGS: the reviewer's held_due_probe.one() for its two "head" runs at a head whose L29c
already posts a record past the due (the probe's "strong" fixture is now the head's, so its strong runs have nothing
to patch): the head's test with clean code, and with the stated take given a cap of one."""
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import held_due_probe as h
if __name__ == "__main__":
    repo, root, logs = sys.argv[1:4]
    Path(logs).mkdir(parents=True, exist_ok=True)
    jobs = [(repo, root, logs, f"head-test-{'cap-one' if c else 'clean'}", False, c) for c in (False, True)]
    with ProcessPoolExecutor(max_workers=2, max_tasks_per_child=1) as pool:
        for line in pool.map(h.one, jobs):
            print(line)
