#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Probe fuzz/import_pcap.py with synthetic captures (kebag-logic/lwSRP#24).

Usage: pcap_probe.py IMPORTER SEED_MRPDU_DIR WORK_DIR

Builds classic pcap files from the seed generator's own MRPDUs (SEED_MRPDU_DIR,
as make_seeds writes OUTPUT_DIR/mrpdu), runs the importer on each in a fresh
output directory, and prints one line per case: the importer's exit status,
its last output line, and the seed files it wrote. Cases: little-endian
microseconds with an untagged, a C-tagged and an S-tagged frame, a non-MRP
frame and a duplicate; big-endian nanoseconds; pcapng; a file shorter than a
pcap header; a truncated last record; and one PDU under two EtherTypes.
"""
import struct
import subprocess
import sys
from pathlib import Path

DST = bytes.fromhex("0180c200000e")
SRC = bytes.fromhex("020000000001")


def frame(ethertype, pdu, tags=()):
    out = DST + SRC
    for tpid, tci in tags:
        out += struct.pack(">HH", tpid, tci)
    return out + struct.pack(">H", ethertype) + pdu


def pcap(frames, order="<", nsec=False, truncate_last=0):
    magic = 0xA1B23C4D if nsec else 0xA1B2C3D4
    out = struct.pack(order + "IHHiIII", magic, 2, 4, 0, 0, 65535, 1)
    for i, f in enumerate(frames):
        cap = len(f)
        body = f[:len(f) - truncate_last] if i == len(frames) - 1 else f
        out += struct.pack(order + "IIII", 1, i, cap, cap) + body
    return out


def run(importer, work, name, content):
    case = work / name
    case.mkdir(parents=True, exist_ok=True)
    cap = case / "in.pcap"
    cap.write_bytes(content)
    out = case / "seeds"
    p = subprocess.run([sys.executable, "-I", str(importer), "--out", str(out), str(cap)],
                       capture_output=True, text=True)
    files = sorted(str(f.relative_to(out)) for f in out.rglob("*") if f.is_file()) if out.exists() else []
    last = (p.stdout + p.stderr).strip().splitlines()[-1:] or [""]
    print(f"{name}: rc={p.returncode} last={last[0]!r} files={files}")


def main():
    importer, seeds, work = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    msrp = (seeds / "msrp-00").read_bytes()[1:]
    mvrp = (seeds / "mvrp-00").read_bytes()[1:]
    mmrp = (seeds / "mmrp-00").read_bytes()[1:]
    good = [
        frame(0x22EA, msrp),
        frame(0x88F5, mvrp, tags=[(0x8100, 2)]),
        frame(0x88F6, mmrp, tags=[(0x88A8, 5), (0x8100, 2)]),
        frame(0x0800, b"\x45" + bytes(40)),
        frame(0x22EA, msrp),
    ]
    run(importer, work, "le-usec-mixed", pcap(good))
    run(importer, work, "be-nsec", pcap(good[:2], order=">", nsec=True))
    run(importer, work, "pcapng", bytes.fromhex("0a0d0d0a") + bytes(28))
    run(importer, work, "short-header", pcap([])[:12])
    run(importer, work, "truncated-last", pcap(good[:2], truncate_last=7))
    run(importer, work, "same-pdu-two-ethertypes", pcap([frame(0x88F5, mvrp), frame(0x88F6, mvrp)]))


if __name__ == "__main__":
    main()
