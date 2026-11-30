#!/usr/bin/env python3
"""mutants_subset.py <engine-dir> <jobs> <name-substring>...: part of the engine mutation arm.

Reviewer-owned driver. Imports <engine-dir>/mutants.py and runs the unmutated control and every
entry of its MUTATIONS whose name contains one of the substrings, through the arm's own stage,
build, run and verdict functions, <jobs> at a time. Prints each verdict as the arm prints it, the
FAIL lines of the named checks included, in list order, unbuffered. Exit 0 only when the control
passes and every selected mutant is caught.
"""
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

engine = Path(sys.argv[1]).resolve()
jobs = int(sys.argv[2])
wanted = sys.argv[3:]
sys.path.insert(0, str(engine))
import mutants  # noqa: E402

chosen = [m for m in mutants.MUTATIONS if any(w in m[0] for w in wanted)]
print(f"selected {len(chosen)} of {len(mutants.MUTATIONS)} mutants", flush=True)
with tempfile.TemporaryDirectory(prefix="r982-mutants-") as td:
    work = Path(td)
    src = mutants.stage(work, "clean")
    run = work / "run_clean"
    exe = mutants.build(src, work, "clean")
    if exe is None or not mutants.generate_image(src, run):
        print("[FAIL] the unmutated sources did not build", flush=True)
        sys.exit(1)

    def planted(mutation):
        lines = []
        return mutants.run_mutant(work, exe, mutation, lines.append), lines

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        control = pool.submit(lambda: mutants.verdict(*mutants.run_harness(exe, run)))
        futures = [pool.submit(planted, m) for m in chosen]
        answer = control.result()
        print(f"control: {answer}", flush=True)
        caught = 0
        for future in futures:
            ok, lines = future.result()
            for line in lines:
                print(line, flush=True)
            caught += ok
    print(f"{caught} of {len(chosen)} selected mutants caught", flush=True)
    sys.exit(0 if answer == "pass" and caught == len(chosen) else 1)
