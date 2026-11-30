#!/usr/bin/env bash
# docs_gates.sh - run the repository's documentation and idiom gates on one checkout and print one line per gate.
#
# Purpose: an independent re-run of the gates a documentation and comment delta must keep green.
# Inputs:  TREE    a clean checkout of the head under review (the gates are the tree's own scripts)
#          PYTHON  a Python that has the pinned Markdown renderer (tools/markdown/requirements.txt)
#          BASE    the merge base the em-dash gate judges added lines against
# Output:  stdout, one line per gate: its exit code, its command, and the last line it printed.
#          The exit code is the number of gates that did not exit 0.
# Run:     docs_gates.sh TREE PYTHON BASE
set -euo pipefail

if [[ $# -ne 3 ]]; then
    echo "usage: docs_gates.sh TREE PYTHON BASE" >&2
    exit 2
fi
tree=$1
python=$2
base=$3
[[ -d "$tree/.git" || -f "$tree/.git" ]] || { echo "docs_gates.sh: $tree is not a checkout" >&2; exit 2; }
[[ -x "$python" ]] || { echo "docs_gates.sh: $python is not an executable Python" >&2; exit 2; }

cd "$tree"
export PYTHONDONTWRITEBYTECODE=1
echo "tree $(git rev-parse HEAD), tracked files modified: $(git status --porcelain --untracked-files=no | wc -l)"

gates=(
    "scripts/docs_inventory.py --check"
    "scripts/check_doc_paths.py"
    "scripts/check_doc_style.py"
    "scripts/check_em_dash.py --base $base"
    "scripts/gen_toc.py --check"
    "scripts/gen_toc.py --verify-anchors"
    "scripts/docs_check.py"
    "scripts/check_py_idiom.py"
    "scripts/check_cpp_idiom.py"
    "scripts/check_sh_idiom.py"
    "scripts/check_sv_idiom.py"
)
failed=0
for gate in "${gates[@]}"; do
    rc=0
    # shellcheck disable=SC2086  # the gate's arguments are split on purpose
    last=$("$python" -B $gate 2>&1 | tail -n 1) || rc=$?
    echo "rc=$rc :: $gate :: $last"
    [[ $rc -eq 0 ]] || failed=$((failed + 1))
done
exit "$failed"
