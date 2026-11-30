#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Reviewer mutation probe of fuzz/import_pcap.py --self-test.

Usage: mutate_importer.py IMPORTER SCRATCH_DIR

Each mutant changes one rule of the importer, is written to SCRATCH_DIR, and
runs its own --self-test. A mutant the self-test does not fail is printed as
SURVIVED. The original must pass.
"""
import subprocess
import sys
from pathlib import Path

MUTANTS = {
    "s-tag kept": ('VLAN_TAGS = {0x8100, 0x88A8}', 'VLAN_TAGS = {0x8100}'),
    "c-tag kept": ('VLAN_TAGS = {0x8100, 0x88A8}', 'VLAN_TAGS = {0x88A8}'),
    "le nsec magic lost": ('    bytes.fromhex("4d3cb2a1"): "<",\n', ''),
    "be nsec magic lost": ('    bytes.fromhex("a1b23c4d"): ">",\n', ''),
    "be usec read as le": ('bytes.fromhex("a1b2c3d4"): ">"', 'bytes.fromhex("a1b2c3d4"): "<"'),
    "repeats kept": ('or (ethertype, pdu) in seen', 'or False'),
    "mvrp octet wrong": ('0x88F5: ("mvrp", 1)', '0x88F5: ("mvrp", 2)'),
    "mmrp to mvrp": ('0x88F6: ("mmrp", 2)', '0x88F6: ("mvrp", 2)'),
    "link type unchecked": ('!= LINKTYPE_ETHERNET', '!= LINKTYPE_ETHERNET and False'),
    "cut frame kept": ('if start + captured > len(data):', 'if False:'),
    "cut header raises": ('print(f"{path}: record header at octet {offset} is truncated; skipped", file=sys.stderr)\n            return',
                          'raise CaptureError(f"{path}: cut")'),
    "receive op wrong": ('RECORD_RX = 0', 'RECORD_RX = 1'),
    "length little-endian": ('struct.pack(">H", len(pdu)) + pdu', 'struct.pack("<H", len(pdu)) + pdu'),
    "parser seed name lacks app": ('f"capture-{harness}-{digest}"', 'f"capture-{digest}"'),
    "count repeats": ('            if ethertype not in APPLICATIONS or (ethertype, pdu) in seen:\n',
                      '            if ethertype in APPLICATIONS and (ethertype, pdu) in seen:\n                written += 1\n            if ethertype not in APPLICATIONS or (ethertype, pdu) in seen:\n'),
    "short pdu kept": ('if len(frame) < offset + 3:', 'if len(frame) < offset + 2:'),
    "record cap 16": ('RECORD_MAX = 0xFFFF', 'RECORD_MAX = 16'),
}


def run(path):
    return subprocess.run([sys.executable, "-I", str(path), "--self-test"], capture_output=True, text=True).returncode


def main():
    source = Path(sys.argv[1]).read_text()
    scratch = Path(sys.argv[2])
    scratch.mkdir(parents=True, exist_ok=True)
    original = scratch / "original.py"
    original.write_text(source)
    print(f"original: rc={run(original)}")
    for name, (old, new) in MUTANTS.items():
        if old not in source:
            print(f"{name}: NOT APPLIED (pattern missing)")
            continue
        mutant = scratch / (name.replace(" ", "_") + ".py")
        mutant.write_text(source.replace(old, new, 1))
        rc = run(mutant)
        print(f"{name}: rc={rc} {'KILLED' if rc != 0 else 'SURVIVED'}")


if __name__ == "__main__":
    main()
