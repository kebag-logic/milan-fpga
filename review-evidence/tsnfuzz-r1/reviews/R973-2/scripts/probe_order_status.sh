#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Re-verification of the seeding-order and exit-status contracts of
# fuzz/run_job.sh (docs/FUZZING.md, Run), each on a disposable copy.
#
# Usage: probe_order_status.sh CHECKOUT WORK
#   O1  captures imported into a fresh FUZZ_WORK before any job: adp and acmp
#       jobs exit 0 and each corpus holds generated and captured seeds.
#   O2  a capture imported after the first job reaches the corpus of the next.
#   L   a same-seed restart appends to the earlier log.
#   S1  a broken build directory gives exit 3.
#   S2  an input that hangs past the 25 s timeout gives exit 4 and a
#       timeout- artifact (a 40 s wait planted in a copy of fuzz_adp.c; it
#       re-sleeps until the time has passed, because libFuzzer's timeout
#       alarm cuts a single sleep() short).
# Prints one result line per case.
set -euo pipefail
checkout=$(realpath "$1")
work=$(realpath -m "$2")
rm -rf "$work"
mkdir -p "$work"
tree=$work/tree
mkdir -p "$tree"
(cd "$checkout" && git archive HEAD) | tar -x -C "$tree"

# Synthetic captures from the importer's own self-test builders.
capture() { # out subtypes... ; payload octet 15 is set to the subtype count
	python3 -I - "$tree/fuzz" "$@" <<'EOF'
import sys
sys.path.insert(0, sys.argv[1])
import import_pcap as ip
out = sys.argv[2]
frames = []
for i, s in enumerate(sys.argv[3:]):
    f = bytearray(ip.synthetic_frame(int(s, 16)))
    f[16] = len(sys.argv) + i
    frames.append(bytes(f))
open(out, "wb").write(ip.synthetic_capture(frames))
EOF
}

fw=$work/fw
capture "$work/first.pcap" fa fc fe
python3 -I "$tree/fuzz/import_pcap.py" --out "$fw/seeds" "$work/first.pcap" >/dev/null
rc_adp=0
FUZZ_WORK=$fw "$tree/fuzz/run_job.sh" adp 1 3 >/dev/null 2>&1 || rc_adp=$?
rc_acmp=0
FUZZ_WORK=$fw "$tree/fuzz/run_job.sh" acmp 1 3 >/dev/null 2>&1 || rc_acmp=$?
gen_adp=$([[ -e $fw/corpus/adp/discover-all ]] && echo yes || echo no)
cap_adp=$(find "$fw/corpus/adp" -name 'capture-*' | wc -l)
gen_acmp=$([[ -e $fw/corpus/acmp/owed-bound ]] && echo yes || echo no)
cap_acmp=$(find "$fw/corpus/acmp" -name 'capture-*' | wc -l)
echo "O1 import before any job: adp exit $rc_adp (generated $gen_adp, captured $cap_adp); acmp exit $rc_acmp (generated $gen_acmp, captured $cap_acmp)"

capture "$work/second.pcap" fa
python3 -I "$tree/fuzz/import_pcap.py" --out "$fw/seeds" "$work/second.pcap" >/dev/null
rc=0
FUZZ_WORK=$fw "$tree/fuzz/run_job.sh" adp 1 3 >/dev/null 2>&1 || rc=$?
missing=0
for f in "$fw/seeds/adp"/capture-*; do
	[[ -e $fw/corpus/adp/${f##*/} ]] || missing=$((missing + 1))
done
echo "O2 import after the first job: adp exit $rc, captured seeds missing from the corpus: $missing"
echo "L same-seed restart: $(grep -c '^=== ' "$fw/logs/adp-1.log") run headers in logs/adp-1.log after two runs"

bad=$work/bad
mkdir -p "$bad/build"
printf 'not a cache\n' >"$bad/build/CMakeCache.txt"
rc=0
FUZZ_WORK=$bad "$tree/fuzz/run_job.sh" adp 1 3 >/dev/null 2>"$work/s1.err" || rc=$?
echo "S1 broken build directory: exit $rc: $(tail -1 "$work/s1.err")"

hang=$work/hang
mkdir -p "$hang"
(cd "$checkout" && git archive HEAD) | tar -x -C "$hang"
python3 -I - "$hang/fuzz/fuzz_adp.c" <<'EOF'
import sys
p = sys.argv[1]
s = open(p).read()
s = "#define _POSIX_C_SOURCE 200809L\n#include <time.h>\n#include <unistd.h>\n" + s
anchor = "int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)\n{\n"
assert s.count(anchor) == 1
s = s.replace(anchor, anchor + "\tif (size == 7u && data[0] == 0x7fu) {\n\t\tfor (time_t end = time(NULL) + 40; time(NULL) < end;) {\n\t\t\tsleep(1);\n\t\t}\n\t}\n")
open(p, "w").write(s)
EOF
hfw=$work/hfw
mkdir -p "$hfw/seeds/adp"
printf '\x7f\x05hang!' >"$hfw/seeds/adp/zz-hang"
rc=0
FUZZ_WORK=$hfw "$hang/fuzz/run_job.sh" adp 1 120 >/dev/null 2>&1 || rc=$?
echo "S2 hanging input: exit $rc, artifacts: $(ls "$hfw/artifacts/adp" | sed 's/-.*/-/' | sort | uniq -c | tr -s ' ' | tr '\n' ' ')"
