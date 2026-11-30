# SPDX-License-Identifier: MIT
"""Probe what import_pcap.py's count and its printed summary count.

Usage: python3 -I probe_importer_count_r6.py IMPORT_PCAP_PY SCRATCH_DIR

Writes one classic pcap holding one ADP frame (two harnesses), and two
300-octet MAAP frames that differ only after octet 255, then runs the importer
on it and prints its exit status, standard output, standard error and the
seed files written. Also runs --self-test and prints its status.
"""
import struct
import subprocess
import sys
from pathlib import Path

importer, scratch = sys.argv[1], Path(sys.argv[2])
scratch.mkdir(parents=True, exist_ok=True)


def frame(subtype, body):
    return bytes.fromhex("91e0f0010000") + bytes.fromhex("0a0000000009") + b"\x22\xf0" + bytes([subtype]) + body


long_a = frame(0xFE, bytes(285))
long_b = long_a[:-1] + b"\x01"
frames = [frame(0xFA, bytes(67)), long_a, long_b]
pcap = struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)
for f in frames:
    pcap += struct.pack("<IIII", 0, 0, len(f), len(f)) + f
capture = scratch / "count.pcap"
capture.write_bytes(pcap)
out = scratch / "seeds"
run = subprocess.run([sys.executable, "-I", importer, "--out", str(out), str(capture)], capture_output=True, text=True)
print("import status", run.returncode)
print("stdout:", run.stdout.strip())
print("stderr:", run.stderr.strip().replace(str(scratch), "SCRATCH"))
print("seed files:", sorted(str(p.relative_to(out)).split("/")[0] for p in out.rglob("*") if p.is_file()))
test = subprocess.run([sys.executable, "-I", importer, "--self-test"], capture_output=True, text=True)
print("self-test status", test.returncode, test.stdout.strip())
