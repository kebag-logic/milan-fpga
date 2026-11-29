#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Self-test coverage probe for fuzz/import_pcap.py.
#
# Usage: probe_import.sh CHECKOUT WORK
# The importer's docstring says --self-test "checks every rule above". Each
# plant copies the importer, breaks one documented rule and runs --self-test.
# CAUGHT means the self-test failed; UNCHECKED means it still passed.
set -euo pipefail
checkout=$(realpath "$1")
work=$(realpath -m "$2")
mkdir -p "$work"
src=$checkout/fuzz/import_pcap.py

echo "control: $(python3 -I "$src" --self-test 2>&1)"

# name | python replacement applied to the source text (old => new)
plants=(
	'I1-individual-destination-kept|destination = frame[:6] if group else ENTITY_MAC|destination = frame[:6]'
	'I2-no-dedup|if frame[14] not in HARNESSES or frame in seen:|if frame[14] not in HARNESSES:'
	'I3-nanosecond-magics-dropped|    bytes.fromhex("4d3cb2a1"): "<",|'
	'I4-linktype-unchecked|!= LINKTYPE_ETHERNET:|!= LINKTYPE_ETHERNET and False:'
	'I5-acmp-to-wrong-harness|0xFC: ("acmp",)|0xFC: ("maap",)'
	'I6-record-header-truncation-raises|print(f"{path}: record header at octet {offset} is truncated; skipped", file=sys.stderr)|raise CaptureError("x")'
)
for p in "${plants[@]}"; do
	name=${p%%|*}
	rest=${p#*|}
	old=${rest%%|*}
	new=${rest#*|}
	copy=$work/$name.py
	python3 -I -c 'import sys; s=open(sys.argv[1]).read(); assert sys.argv[2] in s, "pattern"; open(sys.argv[4],"w").write(s.replace(sys.argv[2], sys.argv[3], 1))' "$src" "$old" "$new" "$copy"
	if python3 -I "$copy" --self-test >"$work/$name.log" 2>&1; then
		echo "$name UNCHECKED (self-test passed)"
	else
		echo "$name CAUGHT: $(tail -1 "$work/$name.log")"
	fi
done
