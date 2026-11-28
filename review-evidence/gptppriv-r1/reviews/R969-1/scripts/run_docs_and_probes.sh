#!/bin/sh
# Reproduce the docs gates at base and head, and two disposable probes on the
# touched history page, in throw-away trees extracted with git archive.
# Usage: OLD_SERIAL=<removed value> run_docs_and_probes.sh <repo> <work-dir> <out-dir>
# The removed value is read from the environment and redacted from outputs.
set -u
REPO=${1:?repo}; W=${2:?work dir}; O=${3:?out dir}
BASE=5ab111e376d53a7a96d7bed117ba327da93c41b6
HEAD=e3fde4489655b1f7771cdfdf114485d237a86b75
F=docs/history/v1/BENCH_FIRSTLIGHT.md
mkdir -p "$W" "$O"
W=$(cd "$W" && pwd); O=$(cd "$O" && pwd)
extract() { mkdir -p "$W/$1" && git -C "$REPO" archive "$2" | tar -x -C "$W/$1"; }
extract base "$BASE"; extract head "$HEAD"; extract p1 "$HEAD"; extract p2 "$HEAD"
for n in base head; do
  (cd "$W/$n" && make docs > "$O/make-docs-$n.log" 2>&1; echo $? > "$O/make-docs-$n.rc")
done
# p1: put the removed serial back on the load line (reintroduction probe).
sed -i "s/--ftdi-serial <serial>/--ftdi-serial ${OLD_SERIAL:?set OLD_SERIAL}/" "$W/p1/$F"
# p2: append a non-ASCII em dash to the touched line (dash-rule probe).
sed -i 's/bench_arty.bit`;/bench_arty.bit` \xe2\x80\x94 probe;/' "$W/p2/$F"
for p in p1 p2; do
  diff "$W/head/$F" "$W/$p/$F" | sed "s/$OLD_SERIAL/<redacted-serial>/g" > "$O/probe-$p.diff"
  (cd "$W/$p" && python3 scripts/check_docs.py > "$O/probe-$p-check_docs.log" 2>&1; echo $? > "$O/probe-$p.rc")
done
for n in base head; do echo "make docs $n rc=$(cat "$O/make-docs-$n.rc")"; done
for p in p1 p2; do echo "probe $p check_docs rc=$(cat "$O/probe-$p.rc")"; done
