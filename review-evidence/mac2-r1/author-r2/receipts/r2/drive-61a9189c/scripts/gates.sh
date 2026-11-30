#!/usr/bin/env bash
# gates.sh OUT_DIR BASE_REV - the repository's local static gates on the lane's head (scratch tooling, not in the
# repository): each gate's output in OUT_DIR/<gate>.txt and its exit in OUT_DIR/summary.txt. BASE_REV is the
# em-dash gate's base, the PR's base branch head. Exit 0 only when every gate exits 0.
set -uo pipefail
[ $# -eq 2 ] || { echo "usage: gates.sh OUT_DIR BASE_REV" >&2; exit 2; }
O=$1; BASE=$2
L=$LANES/962-mac2
export PATH=$VALIDATION_TOOLS/pinned-verilator-5.050:$PATH
mkdir -p "$O"; cd "$L" || exit 2
git rev-parse HEAD > "$O/HEAD"; git status --porcelain > "$O/status.txt"
: > "$O/summary.txt"; st=0
gate() {   # name, then the command
  local name=$1; shift
  nice -n 10 "$@" > "$O/$name.txt" 2>&1; local rc=$?
  echo "$name rc=$rc" >> "$O/summary.txt"; [ $rc -eq 0 ] || st=1
}
gate docs_check python3 scripts/docs_check.py
gate check_doc_style python3 -I scripts/check_doc_style.py
gate check_doc_style_selftest python3 -I scripts/check_doc_style.py --selftest
gate check_doc_paths python3 scripts/check_doc_paths.py
gate check_gptp_docs python3 -I scripts/check_gptp_docs.py
gate check_rtl_source_lists python3 scripts/check_rtl_source_lists.py
gate check_sv_idiom python3 scripts/check_sv_idiom.py
gate check_cpp_idiom python3 scripts/check_cpp_idiom.py
gate check_py_idiom python3 scripts/check_py_idiom.py
gate check_sh_idiom python3 scripts/check_sh_idiom.py
gate check_hygiene python3 scripts/check_hygiene.py --check
gate check_em_dash $VALIDATION_TOOLS/md-venv/bin/python3 scripts/check_em_dash.py --base "$BASE"
gate lint_rtl python3 scripts/lint_rtl.py --check
gate gen_register_reference $WORKSPACE_HOME/litex-milan/venv/bin/python3 scripts/gen_register_reference.py --check
exit $st
