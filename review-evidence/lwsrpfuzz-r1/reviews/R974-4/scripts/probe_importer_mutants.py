# SPDX-License-Identifier: Apache-2.0
"""Reviewer probe: plant one fault at a time in a copy of fuzz/import_pcap.py
and report whether its --self-test catches it (KILLED) or passes (SURVIVED).

Usage: python3 -I probe_importer_mutants.py CHECKOUT SCRATCH
The checkout is only read; each mutant is written to SCRATCH/mutant.py.
"""
import subprocess
import sys
from pathlib import Path

MUTANTS = {
    # The cut is reported only past one record; report a 65535-octet MRPDU too.
    "cut-report-boundary": ("if len(pdu) > RECORD_MAX:", "if len(pdu) >= RECORD_MAX:"),
    # Report the cut length instead of the MRPDU's own length.
    "cut-report-length": ("a {len(pdu)}-octet MRPDU is cut", "a {RECORD_MAX}-octet MRPDU is cut"),
    # Keep a frame whose MRPDU is empty.
    "empty-mrpdu-kept": ("if len(frame) < offset + 3:", "if len(frame) < offset + 2:"),
    # A refusal exits 2 instead of 1.
    "refusal-exit-2": ("        return 1\n    print(f\"import_pcap: {count}", "        return 2\n    print(f\"import_pcap: {count}"),
    # A refusal message drops the file name.
    "refusal-unnamed": ("print(f\"import_pcap: {error}\", file=sys.stderr)",
                        "print(\"import_pcap: refused\", file=sys.stderr)"),
    # The truncated record header report names the wrong octet.
    "header-offset-off-by-one": ("record header at octet {offset}", "record header at octet {offset + 1}"),
    # A clean capture prints a stray report.
    "clean-noise": ("            seen.add((ethertype, pdu))\n",
                    "            seen.add((ethertype, pdu))\n            print('note', file=sys.stderr)\n"),
}


def main():
    checkout, scratch = Path(sys.argv[1]), Path(sys.argv[2])
    source = (checkout / "fuzz" / "import_pcap.py").read_text()
    scratch.mkdir(parents=True, exist_ok=True)
    for name, (old, new) in MUTANTS.items():
        if source.count(old) != 1:
            print(f"{name}: NOT APPLIED (pattern found {source.count(old)} times)")
            continue
        mutant = scratch / "mutant.py"
        mutant.write_text(source.replace(old, new))
        result = subprocess.run([sys.executable, "-I", str(mutant), "--self-test"], capture_output=True, text=True)
        print(f"{name}: {'SURVIVED' if result.returncode == 0 else 'KILLED'} (rc={result.returncode})")
    clean = subprocess.run([sys.executable, "-I", str(checkout / "fuzz" / "import_pcap.py"), "--self-test"],
                           capture_output=True, text=True)
    print(f"unmutated: rc={clean.returncode} {clean.stdout.strip()}")


if __name__ == "__main__":
    main()
