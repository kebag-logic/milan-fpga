#!/usr/bin/env bash
# head_gates_r883_8.sh - reviewer probe: the light gates the round-8 delta touches, run at one checkout.
#
# Usage: head_gates_r883_8.sh TREE OUT
#   TREE  a clean git checkout of the head under review
#   OUT   a directory for one log per gate and the summary gates.txt
#   MD_PYTHON (environment) an interpreter with the pinned Markdown renderer (tools/markdown/requirements.txt)
# Each gate runs from TREE as CI runs it (python3 SCRIPT, the script's own directory on the path), its log kept in
# OUT/<name>.log and its exit status on one summary line; the script exits 1 if any gate's status is not 0.
set -euo pipefail
[ "$#" -eq 2 ] || { sed -n '2,9p' "$0"; exit 2; }
: "${MD_PYTHON:?set MD_PYTHON to an interpreter with the pinned Markdown renderer}"
TREE=$(cd "$1" && pwd)
OUT=$2
mkdir -p "$OUT"
cd "$TREE"
echo "HEAD $(git rev-parse HEAD) porcelain $(git status --porcelain | wc -l)" > "$OUT/gates.txt"
bad=0
gate() {
	local name=$1
	shift
	local rc=0
	"$@" > "$OUT/$name.log" 2>&1 || rc=$?
	echo "GATE $name rc=$rc :: $(tail -n 1 "$OUT/$name.log" | cut -c1-200)" >> "$OUT/gates.txt"
	[ "$rc" -eq 0 ] || bad=1
}
gate check_py_idiom python3 -B scripts/check_py_idiom.py
gate check_py_idiom-selftest python3 -B scripts/check_py_idiom.py --selftest
gate check_cpp_idiom python3 -B scripts/check_cpp_idiom.py
gate check_sh_idiom python3 -B scripts/check_sh_idiom.py
gate check_doc_style python3 -B scripts/check_doc_style.py
gate check_doc_paths python3 -B scripts/check_doc_paths.py
gate docs_inventory python3 -B scripts/docs_inventory.py --check
gate check_em_dash "$MD_PYTHON" -B scripts/check_em_dash.py --base 287bf06fd940cfafd5199f67ca925ea182d9aa63
gate gen_toc "$MD_PYTHON" -B scripts/gen_toc.py --check
gate gen_toc-anchors "$MD_PYTHON" -B scripts/gen_toc.py --verify-anchors
gate docs_check python3 -B scripts/docs_check.py
gate suite_shards-selftest python3 -B scripts/suite_shards.py --selftest
gate ctrl_hot-check python3 -B sw/firmware/ctrl/test/ctrl_hot.py --check
gate ctrl_hot-selftest python3 -B sw/firmware/ctrl/test/ctrl_hot.py --self-test
cat "$OUT/gates.txt"
exit "$bad"
