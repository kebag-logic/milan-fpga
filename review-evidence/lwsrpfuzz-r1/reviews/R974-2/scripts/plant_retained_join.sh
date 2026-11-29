#!/usr/bin/env bash
# Remove mrp_mad_join's refusal on a port holding a refused PDU (mrp.h
# retention contract) in an exported copy, then fuzz fuzz_msrp from its
# generated seeds. Expected: the driver's new declaration check aborts.
# Then replay and minimize the artifact as doc/fuzzing.md instructs, counting
# files that appear in the exported tree. Usage: SCRIPT CHECKOUT WORKDIR
set -uo pipefail
src=$1; work=$2; rm -rf "$work/tree" "$work/build" "$work/seeds" "$work/corpus" "$work/art"; mkdir -p "$work/tree" "$work/corpus" "$work/art"
git -C "$src" archive HEAD | tar -x -C "$work/tree"
python3 -I - "$work/tree/src/core/mrp_mad.c" <<'PY'
import sys
p = sys.argv[1]; t = open(p).read()
old = """                 uint8_t attr_type, const void *attr_val, bool is_new)
{
    if (!app || port_id >= priv_of(app)->n_ports || (priv_of(app)->ports[port_id].in_send || priv_of(app)->ports[port_id].prepared_pdu)) {"""
assert t.count(old) == 1
open(p, "w").write(t.replace(old, old.split(" || (")[0] + ") {")); print("planted: mrp_mad_join accepts a declaration on a retained port")
PY
cmake -S "$work/tree/fuzz" -B "$work/build" -G Ninja -DCMAKE_C_COMPILER=clang >/dev/null && cmake --build "$work/build" -j8 --target fuzz_msrp make_seeds >/dev/null || exit 3
"$work/build/make_seeds" "$work/seeds" && cp "$work/seeds/msrp/"* "$work/corpus/"
"$work/build/fuzz_msrp" -seed=5 -max_total_time=240 -dict="$work/tree/fuzz/mrpdu.dict" -artifact_prefix="$work/art/" "$work/corpus" >"$work/fuzz.log" 2>&1
echo "fuzz_msrp rc=$?; $(grep -m1 'invariant broken' "$work/fuzz.log")"
a=$(ls "$work/art"/crash-* | head -1); cd "$work/tree"; find . -type f | sort >"$work/before"
./../build/fuzz_msrp "$a" >"$work/replay.log" 2>&1; echo "replay rc=$?"
"$work/build/fuzz_msrp" -minimize_crash=1 -runs=20000 -exact_artifact_path="$work/minimized" "$a" >"$work/minimize.log" 2>&1; echo "minimize rc=$?"
find . -type f | sort >"$work/after"; echo "files added to the tree: $(comm -13 "$work/before" "$work/after" | wc -l); $(wc -c <"$a") -> $(wc -c <"$work/minimized") octets"
