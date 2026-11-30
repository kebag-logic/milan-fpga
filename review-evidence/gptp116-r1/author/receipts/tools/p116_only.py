#!/usr/bin/env python3
"""p116_only.py <engine-dir>: the engine mutation arm's control and its #116 mutants only.

Scratch driver, not part of the repository: it imports <engine-dir>/mutants.py and runs the unmutated
control and each P116_MUTATIONS entry through the arm's own stage/build/run_mutant, exactly as
`mutants.py` does for its whole list, so the three new controls can be judged before the full arm runs.
"""
import sys
import tempfile
from pathlib import Path

engine = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(engine))
import mutants  # noqa: E402
from p116_mutants import P116_MUTATIONS  # noqa: E402

with tempfile.TemporaryDirectory(prefix="p116-mutants-") as td:
    work = Path(td)
    src = mutants.stage(work, "clean")
    run = work / "run_clean"
    exe = mutants.build(src, work, "clean")
    assert exe is not None and mutants.generate_image(src, run), "clean build failed"
    print("control:", mutants.verdict(*mutants.run_harness(exe, run)))
    caught = [mutants.run_mutant(work, exe, m) for m in P116_MUTATIONS]
    print(f"{sum(caught)} of {len(caught)} #116 mutants caught")
    sys.exit(0 if all(caught) else 1)
