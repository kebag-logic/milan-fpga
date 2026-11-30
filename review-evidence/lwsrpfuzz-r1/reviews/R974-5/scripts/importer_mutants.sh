#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# Reviewer probe: does the capture importer's self-test catch faults in the
# cut-before-repeat rule and the once-only cut report added at this head?
#
# Usage: importer_mutants.sh CHECKOUT SCRATCH_DIR
# Runs the unmodified self-test, then each mutant on a copy of
# fuzz/import_pcap.py under SCRATCH_DIR (the checkout is never edited), and
# prints the self-test's exit status: a mutant is killed when it is non-zero.
set -u
checkout=$1
scratch=$2
mkdir -p "$scratch"
original=$checkout/fuzz/import_pcap.py

python3 -I "$original" --self-test >/dev/null 2>&1
echo "unmodified: exit $?"

# name|python expression applied to the source text s
mutants=(
    "repeat-test-before-cut (old order)|s.replace('pdu = whole[:RECORD_MAX]\n', 'pdu = whole\n').replace('            digest = hashlib', '            pdu = pdu[:RECORD_MAX]\n            digest = hashlib')"
    "report-every-long-frame|s.replace('            if ethertype not in APPLICATIONS or (ethertype, pdu) in seen:\n                continue\n            seen.add((ethertype, pdu))\n            harness, application = APPLICATIONS[ethertype]\n            if len(whole) > RECORD_MAX:\n                print(', '            if ethertype in APPLICATIONS and len(whole) > RECORD_MAX:\n                print(').replace('                      file=sys.stderr)\n            digest', '                      file=sys.stderr)\n            if ethertype not in APPLICATIONS or (ethertype, pdu) in seen:\n                continue\n            seen.add((ethertype, pdu))\n            harness, application = APPLICATIONS[ethertype]\n            digest')"
    "report-at-65535 (>=)|s.replace('if len(whole) > RECORD_MAX:', 'if len(whole) >= RECORD_MAX:')"
    "cut-one-short|s.replace('pdu = whole[:RECORD_MAX]', 'pdu = whole[:RECORD_MAX - 1]')"
    "report-without-length|s.replace('a {len(whole)}-octet MRPDU is cut', 'an MRPDU is cut')"
    "report-cut-length-not-whole|s.replace('a {len(whole)}-octet MRPDU is cut', 'a {len(pdu)}-octet MRPDU is cut')"
)
for entry in "${mutants[@]}"; do
    name=${entry%%|*}
    expr=${entry#*|}
    copy=$scratch/import_pcap_mutant.py
    python3 -I -c "import sys; s=open(sys.argv[1]).read(); t=$expr; assert t != s, 'mutant did not apply'; open(sys.argv[2],'w').write(t)" \
        "$original" "$copy" || { echo "$name: NOT APPLIED"; continue; }
    python3 -I "$copy" --self-test >/dev/null 2>&1
    rc=$?
    if ((rc != 0)); then echo "$name: killed (exit $rc)"; else echo "$name: SURVIVED"; fi
done
