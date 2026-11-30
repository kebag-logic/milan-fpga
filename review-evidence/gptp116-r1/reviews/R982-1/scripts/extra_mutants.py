#!/usr/bin/env python3
"""extra_mutants.py <engine-dir> <jobs>: reviewer-planted probes around the #116 release logic.

Disposable probes, never committed. Each plants one edit in a staged copy of the engine RTL
through the arm's own stage/build/run functions (<engine-dir>/mutants.py) and prints the tally
and the first failing checks, so the report can say which committed checks guard which line.
A probe that leaves the tally all-pass shows a behaviour no committed check distinguishes.
"""
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

engine = Path(sys.argv[1]).resolve()
jobs = int(sys.argv[2])
sys.path.insert(0, str(engine))
import mutants  # noqa: E402

ENGINE = "top/KL_gptp_engine.sv"
ARM = "        if (ann_frame_capture_r)\n          ann_fin_wait_r <= 3'd3;\n"
PROBES = [
    ("X1 the accepted event no longer cancels the countdown",
     "        if (ann_event_capture_r) begin\n          ann_fin_wait_r <= '0;\n",
     "        if (ann_event_capture_r) begin\n"),
    ("X2 the countdown expires without releasing",
     "        if (ann_fin_wait_r == 3'd1) ann_ctx_busy_r <= 1'b0;\n", ""),
    ("X3 the countdown is two clocks",
     ARM, ARM.replace("3'd3", "3'd2")),
    ("X4 a one-octet frame does not arm the countdown (candidate qualification)",
     ARM, ARM.replace("if (ann_frame_capture_r)", "if (ann_frame_capture_r && !rx_sof_i)")),
    ("X5 a failed push keeps the context",
     "          if (!push_w) ann_ctx_busy_r <= 1'b0;\n", ""),
    ("X6 a frame started while the context is owned is captured",
     "        ann_frame_capture_r <= !ann_ctx_busy_r;\n",
     "        ann_frame_capture_r <= 1'b1;\n"),
]


def run(work: Path, probe):
    name, pattern, replacement = probe
    src_text = (mutants.HDL / ENGINE).read_text(encoding="utf-8")
    if src_text.count(pattern) != 1:
        return name, f"pattern appears {src_text.count(pattern)} times", []
    tag = name.split()[0]
    own = Path(tempfile.mkdtemp(prefix="probe-", dir=work))
    src = mutants.stage(own, tag, (ENGINE, [(pattern, replacement)]))
    rundir = own / f"run_{tag}"
    if not mutants.generate_image(src, rundir):
        return name, "image refused", []
    exe = mutants.build(src, own, tag)
    if exe is None:
        return name, "did not build", []
    rc, output = mutants.run_harness(exe, rundir)
    fails = [line for line in output.splitlines() if line.startswith("FAIL ")]
    tally = [line for line in output.splitlines() if " checks: " in line]
    return name, f"rc {rc}; {tally[-1] if tally else 'no tally'}", fails


with tempfile.TemporaryDirectory(prefix="r982-extra-") as td:
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for name, verdict, fails in pool.map(lambda p: run(Path(td), p), PROBES):
            print(f"{name}: {verdict}", flush=True)
            for line in fails[:5]:
                print(f"    {line}", flush=True)
