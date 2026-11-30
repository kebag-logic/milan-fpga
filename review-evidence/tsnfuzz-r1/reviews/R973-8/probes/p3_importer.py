#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Probe P3: one importer edge the docstring's cut report wording covers.

Usage: python3 -I p3_importer.py IMPORT_PCAP_PY WORKDIR
Imports a capture holding a 255-octet MAAP frame and then a 265-octet frame
with the same first 255 octets, and prints the count, the seeds and the
reports, so a reader sees whether the longer frame's cut is reported.
"""
import importlib.util, io, contextlib, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("imp", sys.argv[1])
imp = importlib.util.module_from_spec(spec); spec.loader.exec_module(imp)
work = Path(sys.argv[2]); work.mkdir(parents=True, exist_ok=True)
short = imp.synthetic_frame(0xFE, body_octets=240)        # 255 octets
long_ = short + bytes(10)                                 # 265, same first 255
for name, order in (("short-then-long", [short, long_]), ("long-then-short", [long_, short])):
    cap = work / f"{name}.pcap"; cap.write_bytes(imp.synthetic_capture(order))
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        n = imp.import_captures(work / name, [cap])
    print(f"{name}: lengths {[len(f) for f in order]}, distinct records {n}, "
          f"seeds {sorted(p.name for p in (work / name).rglob('*') if p.is_file())}, "
          f"reports {err.getvalue().strip().replace(str(work) + '/', '') or '(none)'}")
