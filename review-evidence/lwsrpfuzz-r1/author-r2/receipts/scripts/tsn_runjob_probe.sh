#!/usr/bin/env bash
# Scratch probe (not committed): tsn-c-stack fuzz/run_job.sh seeding order,
# exit statuses and restart log, on disposable exports of a commit.
# Usage: tsn_runjob_probe.sh REPO COMMIT WORK GEN_PCAP_PY
set -uo pipefail
repo=$1 commit=$2 work=$3 gen=$4
mkdir -p "$work"
export_tree() { mkdir -p "$1" && git -C "$repo" archive "$commit" | tar -x -C "$1"; }
src=$work/src; export_tree "$src"
python3 -I "$gen" "$work/caps" >/dev/null
cap=$work/caps/le-usec.pcap
cd "$src"

echo "== A: capture imported before the first job, fresh FUZZ_WORK"
wa=$work/A
python3 -I fuzz/import_pcap.py --out "$wa/seeds" "$cap" | tail -1
FUZZ_WORK=$wa fuzz/run_job.sh adp 1 5; echo "adp rc=$?"
FUZZ_WORK=$wa fuzz/run_job.sh acmp 1 5; echo "acmp (no captured ACMP frame) rc=$?"
echo "adp corpus: generated discover-all $(test -e "$wa/corpus/adp/discover-all" && echo present || echo MISSING), captured $(ls "$wa/corpus/adp" | grep -c '^capture-')"
echo "acmp corpus: generated message-06 $(test -e "$wa/corpus/acmp/message-06" && echo present || echo MISSING)"

echo "== B: one job, then an import, then a second job"
wb=$work/B
FUZZ_WORK=$wb fuzz/run_job.sh maap 2 5; echo "first maap rc=$?"
python3 -I fuzz/import_pcap.py --out "$wb/seeds" "$cap" | tail -1
FUZZ_WORK=$wb fuzz/run_job.sh maap 3 5; echo "second maap rc=$?"
for f in "$wb/seeds/maap"/capture-*; do
  echo "imported $(basename "$f") in corpus: $(test -e "$wb/corpus/maap/$(basename "$f")" && echo yes || echo NO)"
done

echo "== C: same-seed restart keeps the earlier log"
FUZZ_WORK=$wb fuzz/run_job.sh maap 3 5; echo "restart rc=$?"
echo "runs recorded in maap-3.log: $(grep -c '^=== ' "$wb/logs/maap-3.log") (expected 2)"

echo "== D: forced setup failure (the build directory is a file)"
wd=$work/D; mkdir -p "$wd"; : > "$wd/build"
FUZZ_WORK=$wd fuzz/run_job.sh adp 1 5 2>"$work/D.err"; echo "rc=$? (expected 3): $(tail -1 "$work/D.err")"

echo "== G: FUZZ_WORK inside the checkout"
FUZZ_WORK=$src/inside fuzz/run_job.sh adp 1 5 2>"$work/G.err"; echo "rc=$? (expected 2), created: $(test -e "$src/inside" && echo yes || echo no): $(tail -1 "$work/G.err")"

echo "== E: forced timeout (a plant spins on a 77-octet frame)"
ps=$work/plant-spin; export_tree "$ps"
python3 -I - "$ps/src/adp.c" <<'PY'
import sys
p = sys.argv[1]; s = open(p).read()
old = "\tif (len < ADP_FRAME_BYTES || wire_be16(frame + 12) != ADP_ETHERTYPE ||"
assert s.count(old) == 1
spin = "\tif (len == 77u) {\n\t\tfor (volatile unsigned long i = 0; i < 400000000000ul; ++i) {\n\t\t}\n\t}\n"
open(p, "w").write(s.replace(old, spin + old))
PY
we=$work/E; mkdir -p "$we/seeds/adp"; head -c 79 /dev/zero | tr '\0' '\001' > "$we/seeds/adp/spin"; printf '\000\115' | dd of="$we/seeds/adp/spin" conv=notrunc 2>/dev/null
(cd "$ps" && FUZZ_WORK=$we fuzz/run_job.sh adp 1 60); echo "rc=$? (expected 4), artifacts: $(ls "$we/artifacts/adp" | tr '\n' ' ')"

echo "== F: a finding (the reviewer's M07 plant: short-frame read)"
pf=$work/plant-m07; export_tree "$pf"
sed -i 's/if (len < ADP_FRAME_BYTES || wire_be16(frame + 12) != ADP_ETHERTYPE ||/if (len < 20u || wire_be16(frame + 12) != ADP_ETHERTYPE ||/' "$pf/src/adp.c"
wf=$work/F
(cd "$pf" && FUZZ_WORK=$wf fuzz/run_job.sh adp 1 120); echo "rc=$? (expected 1), artifacts: $(ls "$wf/artifacts/adp" | tr '\n' ' ')"
