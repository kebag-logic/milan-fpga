#!/usr/bin/env bash
# Plant a wrong protocol value in a copy of the core, write that copy's seeds
# with its own make_seeds (as fuzz/run_job.sh does) and replay them through
# the harness, to see whether the harness's spec-spelled check reports it.
# Usage: probe_oracles.sh CHECKOUT WORK
#   O1 src/maap.c writes maap_version 2 (IEEE 1722-2016 B.2.3 requires 1)
#   O2 include/adp.h ADP_ADVERTISE_MS 6000 (Milan v1.2 Table 5.50: 5000)
#   O3 include/acmp.h ACMP_ETHERTYPE 0x22F1 (IEEE 1722-2016 Table 5: 0x22F0)
# Each copy comes from git archive HEAD, so the checkout is not touched.
set -uo pipefail
checkout=$1 work=$2
plant() { # name harness file old new
	local dir=$work/$1
	rm -rf "$dir"; mkdir -p "$dir/src"
	git -C "$checkout" archive HEAD | tar -x -C "$dir/src"
	grep -q -- "$4" "$dir/src/$3" || { echo "$1: plant text not found"; return; }
	sed -i "s/$4/$5/" "$dir/src/$3"
	cmake -S "$dir/src/fuzz" -B "$dir/build" -DCMAKE_C_COMPILER=clang >/dev/null 2>&1
	cmake --build "$dir/build" -j8 --target "fuzz_$2" make_seeds >/dev/null 2>&1 || { echo "$1: build failed"; return; }
	# Seeds from the planted tree's own make_seeds, as run_job.sh writes them.
	"$dir/build/make_seeds" "$dir/seeds" || { echo "$1: make_seeds failed"; return; }
	(cd "$dir" && "$dir/build/fuzz_$2" -runs=0 -artifact_prefix="$dir/" "$dir/seeds/$2" >"$dir/replay.log" 2>&1)
	echo "$1: replay rc=$? $(grep -m1 -o 'fuzz invariant broken: .*' "$dir/replay.log" || echo 'no invariant broken')"
}
plant O1 maap src/maap.c 'f\[16\] = 0x08u;' 'f[16] = 0x10u;' &
plant O2 adp include/adp.h 'ADP_ADVERTISE_MS 5000u' 'ADP_ADVERTISE_MS 6000u' &
plant O3 acmp include/acmp.h 'ACMP_ETHERTYPE 0x22[Ff]0' 'ACMP_ETHERTYPE 0x22F1' &
wait
