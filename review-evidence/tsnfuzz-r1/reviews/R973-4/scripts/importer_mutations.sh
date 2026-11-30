#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Planted-defect probe for the capture importer's self-test.
#
# Usage: importer_mutations.sh CHECKOUT SCRATCH
#   CHECKOUT  repository checkout holding fuzz/import_pcap.py (read only)
#   SCRATCH   disposable directory; each mutant is a copy written there
#
# Each mutant changes one line of fuzz/import_pcap.py that the reviewed delta
# claims the self-test now checks (a report, the octet offset, the refusal
# exit status). The self-test must fail on every mutant; the unmutated copy
# must pass. Prints one line per mutant: KILLED (self-test failed) or SURVIVED.
set -uo pipefail

checkout=$1
scratch=$2
mkdir -p "$scratch"
src=$checkout/fuzz/import_pcap.py

# name|sed expression applied to the copy
mutants=(
	'baseline|s/^$//'
	'no-cut-report|s/print(f"a {len(frame)}-octet frame is cut/pass  # print(f"a {len(frame)}-octet frame is cut/'
	'cut-length-wrong|s/a {len(frame)}-octet frame/a {len(payload) if False else RECORD_MAX}-octet frame/'
	'header-offset-wrong|s/record header at octet {offset} is truncated/record header at octet {offset + 1} is truncated/'
	'frame-report-no-file|s/print(f"{path}: frame at octet/print(f"frame at octet/'
	'refusal-exit-2|s/        return 1$/        return 2/'
	'refusal-no-name|s/print(f"import_pcap: {error}"/print("import_pcap: refused"/'
	'stray-report|s/    seen = set()/    seen = set(); print("note", file=sys.stderr)/'
)
for entry in "${mutants[@]}"; do
	name=${entry%%|*}
	expr=${entry#*|}
	copy=$scratch/$name.py
	sed "$expr" "$src" >"$copy"
	if [[ $name != baseline ]] && cmp -s "$src" "$copy"; then
		echo "$name: NOT APPLIED"
		continue
	fi
	if python3 -I "$copy" --self-test >/dev/null 2>&1; then
		[[ $name == baseline ]] && { echo "baseline: self-test passes"; continue; }
		echo "$name: SURVIVED"
	else
		echo "$name: KILLED"
	fi
done
