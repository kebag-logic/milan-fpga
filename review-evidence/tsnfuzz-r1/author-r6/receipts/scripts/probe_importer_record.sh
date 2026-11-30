#!/usr/bin/env bash
# Scratch copy (not committed) of R973-5's scripts/probe_importer.sh with the
# plant strings of M1, M2 and M6 updated from frame to record, the round-6 name.
# SPDX-License-Identifier: MIT
#
# Plant defects in a scratch copy of fuzz/import_pcap.py and check that its
# --self-test fails on each, then run the reviewed importer on a capture
# holding two long frames that share their first 255 octets, and check the
# make_seeds path-refusal message for a directory and for a seed file.
#
# Usage: probe_importer.sh CHECKOUT SCRATCH BUILD
#   CHECKOUT  the reviewed checkout
#   SCRATCH   an empty scratch directory
#   BUILD     a fuzz build directory holding make_seeds
set -u
checkout=$1
scratch=$2
build=$3
mkdir -p "$scratch"

# name | python expression applied to the source text
mutants=(
	'M1 report before the repeat check|s.replace("            if record[14] not in HARNESSES or record in seen:\n                continue\n            seen.add(record)\n            if len(whole) > RECORD_MAX:\n                print(","            if len(whole) > RECORD_MAX:\n                print(").replace("                      file=sys.stderr)\n            for harness","                      file=sys.stderr)\n            if record[14] not in HARNESSES or record in seen:\n                continue\n            seen.add(record)\n            for harness")'
	'M2 repeats found on the whole frame|s.replace("or record in seen:","or whole in seen:").replace("seen.add(record)","seen.add(whole)")'
	'M3 no cut report|s.replace("print(f\"{capture}: a {len(whole)}","None and print(f\"{capture}: a {len(whole)}")'
	'M4 report without the file name|s.replace("print(f\"{capture}: a {len(whole)}","print(f\"a {len(whole)}")'
	'M5 report a 255-octet frame too|s.replace("if len(whole) > RECORD_MAX:","if len(whole) >= RECORD_MAX:")'
	'M6 cut to 254 octets|s.replace("record = whole[:RECORD_MAX]","record = whole[:RECORD_MAX - 1]")'
)
for entry in "${mutants[@]}"; do
	name=${entry%%|*}
	expr=${entry#*|}
	copy=$scratch/import_pcap_mutant.py
	python3 -I -c 'import sys; s=open(sys.argv[1]).read(); t=eval(sys.argv[2]); assert t != s, "mutant did not apply"; open(sys.argv[3],"w").write(t)' \
		"$checkout/fuzz/import_pcap.py" "$expr" "$copy" || { echo "$name: NOT APPLIED"; continue; }
	if python3 -I "$copy" --self-test >"$scratch/mutant.log" 2>&1; then
		echo "$name: SURVIVED"
	else
		echo "$name: killed ($(tail -n1 "$scratch/mutant.log"))"
	fi
done

echo "== two long frames, one record: the reviewed importer"
python3 -I - "$scratch/two-long.pcap" <<'EOF'
import struct, sys
frame = bytes.fromhex("91e0f0010000" "0a0000000009" "22f0") + bytes([0xFE]) + bytes(i & 0xFF for i in range(300))
other = frame[:-1] + b"\x00"
out = struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)
for f in (frame, other, frame):
    out += struct.pack("<IIII", 0, 0, len(f), len(f)) + f
open(sys.argv[1], "wb").write(out)
EOF
rm -rf "$scratch/seeds"
python3 -I "$checkout/fuzz/import_pcap.py" --out "$scratch/seeds" "$scratch/two-long.pcap"
echo "status $?; seeds: $(find "$scratch/seeds" -type f | wc -l)"

echo "== make_seeds path refusals"
# A real output directory of 4093 octets: OUTPUT_DIR/adp does not fit,
# so the harness directory path itself (no NAME) is refused.
deep=$scratch/deep
part=$(printf 'p%.0s' $(seq 1 200))
path=$deep
while ((${#path} + 201 < 4093)); do path=$path/$part; done
path=$path/$(printf 'q%.0s' $(seq 1 $((4093 - ${#path} - 1))))
mkdir -p "$path"
echo "output dir length ${#path}"
"$build/make_seeds" "$path" 2>&1 | sed "s|$path|OUTPUT_DIR|"
echo "directory refusal status ${PIPESTATUS[0]}"
rm -rf "$deep"
# A real output directory whose path leaves room for OUTPUT_DIR/adp but not
# for OUTPUT_DIR/adp/NAME; each component stays under NAME_MAX.
deep=$scratch/deep
part=$(printf 'p%.0s' $(seq 1 200))
path=$deep
while ((${#path} + 201 < 4080)); do path=$path/$part; done
pad=$((4080 - ${#path} - 1))
path=$path/$(printf 'q%.0s' $(seq 1 "$pad"))
mkdir -p "$path"
echo "output dir length ${#path}"
"$build/make_seeds" "$path" 2>&1 | sed "s|$path|OUTPUT_DIR|"
echo "seed-file refusal status ${PIPESTATUS[0]}"
rm -rf "$deep"
