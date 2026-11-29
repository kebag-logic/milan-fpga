#!/usr/bin/env bash
# Plant single defects in fuzz/import_pcap.py and report which ones its
# --self-test detects. A SURVIVED mutant is a rule the self-test does not check.
# Usage: importer_selftest_mutants.sh CHECKOUT WORKDIR
set -uo pipefail
src=$1/fuzz/import_pcap.py; work=$2; mkdir -p "$work"
mutate() { python3 -I -c '
import sys
t = open(sys.argv[1]).read(); old, new = sys.argv[3], sys.argv[4]
assert t.count(old) == 1, old
open(sys.argv[2], "w").write(t.replace(old, new))' "$src" "$work/m-$1.py" "$2" "$3"; }
run() { name=$1; mutate "$@" || { echo "$name: mutation did not apply"; return; }
  out=$(cd "$work" && python3 -I "m-$name.py" --self-test 2>&1); rc=$?
  echo "$name rc=$rc $([ $rc = 0 ] && echo SURVIVED || echo KILLED) :: ${out##*$'\n'}"; }
out=$(cd "$work" && python3 -I "$src" --self-test 2>&1); echo "unmutated rc=$? :: ${out##*$'\n'}"
run nsec-magic-dropped '    bytes.fromhex("4d3cb2a1"): "<",
' ''
run linktype-unchecked '!= LINKTYPE_ETHERNET:' '== -1:'
run dedupe-dropped ' or (ethertype, pdu) in seen' ''
run record-op-wrong 'RECORD_RX = 0' 'RECORD_RX = 5'
run mrpdu-app-octet-wrong '0x88F5: ("mvrp", 1)' '0x88F5: ("mvrp", 2)'
run record-len-wrong 'struct.pack(">H", len(pdu)) + pdu' 'struct.pack(">H", len(pdu) + 1) + pdu'
run msrp-written-as-mvrp '0x22EA: ("msrp", 0)' '0x22EA: ("mvrp", 0)'
run ctag-not-stripped 'VLAN_TAGS = {0x8100, 0x88A8}' 'VLAN_TAGS = {0x88A8}'
