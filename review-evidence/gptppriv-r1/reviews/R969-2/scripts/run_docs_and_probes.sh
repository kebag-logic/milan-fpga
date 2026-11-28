#!/usr/bin/env bash
# Run `make docs` on git-archive trees of base, prior head and head in
# parallel, then a gate-characterization probe on a disposable head copy.
# Usage: run_docs_and_probes.sh <repo> <packet-dir>
set -uo pipefail
repo=$1 pk=$2
S=$pk/scratch/trees R=$pk/receipts
BASE=5ab111e376d53a7a96d7bed117ba327da93c41b6
PRIOR=e3fde4489655b1f7771cdfdf114485d237a86b75
HEAD_=9675311ab0a19bd32f1a521faa5b1c81319527a4
rm -rf "$S"; mkdir -p "$S" "$R"
for r in $BASE $PRIOR $HEAD_; do
  mkdir -p "$S/${r:0:7}"; git -C "$repo" archive "$r" | tar -x -C "$S/${r:0:7}"
done
run() { ( cd "$S/$1" && make docs > "$R/make-docs-$2.log" 2>&1; echo $? > "$R/make-docs-$2.rc" ) & }
run ${BASE:0:7} base; run ${PRIOR:0:7} prior; run ${HEAD_:0:7} head
wait
# Probe p3: put a lab-unit-shaped identity back into the redacted head line
# (synthetic value, not a real unit) and see whether the docs gate notices.
cp -a "$S/${HEAD_:0:7}" "$S/probe-p3"
f=docs/history/v1/prototype/BENCH_OPERATIONS.md
sed -i 's/G=xxxxxxFFFExxxxxx P=xxxxxxFFFExxxxxx/G=0A1B2CFFFE3D4E5F P=0A1B2CFFFE3D4E5F/' "$S/probe-p3/$f"
diff -u "$S/${HEAD_:0:7}/$f" "$S/probe-p3/$f" | sed -E "s#$S/##g" > "$R/probe-p3.diff"
( cd "$S/probe-p3" && python3 scripts/check_docs.py > "$R/probe-p3-check_docs.log" 2>&1; echo $? > "$R/probe-p3.rc" )
# ASCII check of every added line in the delta
git -C "$repo" diff $BASE $HEAD_ | grep -E '^\+[^+]' | LC_ALL=C grep -c -P '[^\x00-\x7F]' > "$R/ascii-added-lines.txt" || true
for r in base prior head; do echo "$r rc=$(cat $R/make-docs-$r.rc) sha256=$(sha256sum < $R/make-docs-$r.log | cut -c1-64)"; done
echo "probe-p3 rc=$(cat $R/probe-p3.rc)"; echo "non-ASCII added lines: $(cat $R/ascii-added-lines.txt)"
