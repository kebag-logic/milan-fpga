#!/usr/bin/env python3
"""Mutate fuzz/import_pcap.py one line at a time and run its self-test.

Usage: importer_mutants.py CHECKOUT SCRATCH
  CHECKOUT  a tsn-c-stack checkout at the reviewed head (read only)
  SCRATCH   a directory outside the checkout for the mutated copies

Each mutant replaces exactly one occurrence of a line of the importer in a
copy, then runs `python3 -I COPY --self-test`. KILLED means the self-test
failed; SURVIVED means it passed with the defect present. Prints one line per
mutant; exits 0 always: the reader judges the table.
"""
from pathlib import Path
import subprocess
import sys

MUTANTS = [
    ("I01 S-tag not removed", "VLAN_TAGS = {0x8100, 0x88A8}", "VLAN_TAGS = {0x8100}"),
    ("I02 record cut at 254", "RECORD_MAX = 255", "RECORD_MAX = 254"),
    ("I03 repeats written again", "if record[14] not in HARNESSES or record in seen:", "if record[14] not in HARNESSES:"),
    ("I04 group destination replaced", "destination = frame[:6] if group else ENTITY_MAC",
     "destination = ENTITY_MAC"),
    ("I05 individual destination kept", "destination = frame[:6] if group else ENTITY_MAC",
     "destination = frame[:6]"),
    ("I06 source kept", "return destination + PEER_MAC + frame[12:]", "return destination + frame[6:]"),
    ("I07 ADP not sent to acmp_adp", 'HARNESSES = {0xFA: ("adp", "acmp_adp"),', 'HARNESSES = {0xFA: ("adp",),'),
    ("I08 truncated frame written", "        if start + captured > len(data):\n",
     "        if False:\n"),
    ("I09 refusal exits 3", "        return 1\n", "        return 3\n"),
    ("I10 nanosecond magic unknown", '    bytes.fromhex("a1b23c4d"): ">",\n', ""),
    ("I11 only one tag removed", "    while len(frame) >= 18 and", "    if len(frame) >= 18 and"),
    ("I12 link type not checked", "if struct.unpack(order + \"I\", data[20:24])[0] != LINKTYPE_ETHERNET:", "if False:"),
    ("I13 cut reported for every long frame", "            seen.add(record)\n            if len(whole) > RECORD_MAX:",
     "            seen.add(record)\n            pass\n        for whole in [whole]:\n            if False:"),
    ("I14 count per seed file", "            written += 1\n", "            written += len(HARNESSES[record[14]])\n"),
    ("I15 EtherType not checked", "if frame is None or struct.unpack(\">H\", frame[12:14])[0] != ETHERTYPE_AVTP:",
     "if frame is None:"),
    ("I16 runt frame accepted", "return frame if len(frame) >= 15 else None", "return frame"),
    ("I17 truncated header not reported", '            print(f"{path}: record header at octet {offset} is truncated; skipped", file=sys.stderr)\n', ""),
    ("I18 cut report names no length", 'a {len(whole)}-octet frame is cut', 'a frame is cut'),
    ("I19 seed name not from content", 'name = "capture-" + hashlib.sha1(record).hexdigest()[:12]',
     'name = "capture-" + hashlib.sha1(record[:20]).hexdigest()[:12]'),
    ("I20 record length octet wrong", "bytes([RECORD_RX, len(record)]) + record", "bytes([RECORD_RX, 255]) + record"),
    ("I21 success message says frames", "distinct control records written", "control frames written"),
    ("I22 success exits 1", '    print(f"import_pcap: {count} distinct control records written")\n    return 0',
     '    print(f"import_pcap: {count} distinct control records written")\n    return 1'),
    ("I23 short tagged frame crashes", "while len(frame) >= 18 and", "while len(frame) >= 14 and"),
]


def main(argv):
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    source = (Path(argv[1]) / "fuzz" / "import_pcap.py").read_text()
    scratch = Path(argv[2])
    scratch.mkdir(parents=True, exist_ok=True)
    for name, old, new in MUTANTS:
        if source.count(old) != 1:
            print(f"{name}: NOT-APPLIED ({source.count(old)} occurrences)")
            continue
        directory = scratch / name.split()[0]
        directory.mkdir(exist_ok=True)
        copy = directory / "import_pcap.py"
        copy.write_text(source.replace(old, new))
        done = subprocess.run([sys.executable, "-I", str(copy), "--self-test"], capture_output=True, text=True)
        last = (done.stderr.strip() or done.stdout.strip()).splitlines()[-1:]
        print(f"{name}: {'SURVIVED' if done.returncode == 0 else 'KILLED'} (status {done.returncode}, {last})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
