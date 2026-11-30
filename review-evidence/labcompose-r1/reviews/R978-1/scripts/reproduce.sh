#!/usr/bin/env bash
# reproduce.sh - rerun the R978-1 review's checks and probes on a disposable copy of the reviewed tree.
#
# What it does: runs, in this order, the firmware host gate (plain arms), the GMII/MII stage test and its plants,
# gate 40's self-test, the documentation and idiom gates, the CI scope self-test, the gPTP egress loop on every
# shape with its mutant controls, and this review's own probes (probe_soc_wiring.py, probe_plat.py with
# probes_plat.json and the tests of probe_tests_gstat_latch.inc, probe_aecp_header.py). Each writes one log under
# OUT. Nothing is run in, or written to, the review clone: REPO and PROBE are disposable copies of it.
#
# Inputs (environment):
#   REPO     a disposable copy of the tree at the reviewed head, submodules initialised (read-only use)
#   PROBE    a second disposable copy (probes edit and restore files in it; probe tests are appended to its
#            sw/firmware/ctrl/test/test_plat_phy.cpp)
#   OUT      an empty directory for logs and build trees
#   LITEX_PY the interpreter that imports the pinned LiteX stack
#   MD_PY    the interpreter that carries the pinned Markdown renderer and wavedrom
#   VERILATOR the pinned Verilator 5.050 binary
# Outputs: OUT/*.log, each ending in its command's exit status. Exit 0 when every command ran (verdicts are read
# from the logs: the probes are expected to show failing checks or passing gates, as REPORT.md states).
#
# Run: REPO=... PROBE=... OUT=... LITEX_PY=... MD_PY=... VERILATOR=... bash reproduce.sh
set -euo pipefail
: "${REPO:?}" "${PROBE:?}" "${OUT:?}" "${LITEX_PY:?}" "${MD_PY:?}" "${VERILATOR:?}"
here="$(cd "$(dirname "$0")" && pwd)"
base=287bf06fd940cfafd5199f67ca925ea182d9aa63
mkdir -p "$OUT"
export VERILATOR MILAN_LITEX_PYTHON="$LITEX_PY"

run() {  # run NAME DIR COMMAND...: one command, its output and exit status in OUT/NAME.log
  local name="$1" dir="$2"; shift 2
  ( cd "$dir" && "$@" ) > "$OUT/$name.log" 2>&1 && echo "rc=0" >> "$OUT/$name.log" || echo "rc=$?" >> "$OUT/$name.log"
}

run fw-plain "$REPO" python3 sw/firmware/ctrl/test/test_ctrl_firmware.py --require-rv32 --jobs 4 --build-dir "$OUT/fw-plain"
run gmii-mii "$REPO/sw/litex" "$LITEX_PY" test_milan_gmii_mii.py
run gmii-mii-selftest "$REPO/sw/litex" "$LITEX_PY" test_milan_gmii_mii.py --self-test
run model-id-selftest "$REPO" python3 sw/builder/model_id_ledger.py --selftest
run ci-scope-selftest "$REPO" python3 scripts/ci_scope.py --selftest
for gate in check_doc_style.py docs_check.py check_py_idiom.py check_gptp_docs.py; do
  run "docs-$gate" "$REPO" python3 "scripts/$gate"
done
run docs-inventory "$REPO" python3 scripts/docs_inventory.py --check
run docs-naming "$REPO" python3 scripts/measure_naming.py --check
run docs-baremetal "$REPO" python3 scripts/check_baremetal_only.py --check
run docs-em-dash "$REPO" "$MD_PY" scripts/check_em_dash.py --base "$base"
run docs-register-reference "$REPO" "$MD_PY" scripts/gen_register_reference.py --check
run docs-toc "$REPO" "$MD_PY" scripts/gen_toc.py --check
run gptp-txts-mutants "$PROBE/tb/verilator/gptp_txts" make mutants
run probe-soc-wiring "$PROBE" python3 -I "$here/probe_soc_wiring.py" --repo "$PROBE" --python "$LITEX_PY"
python3 -I - "$PROBE/sw/firmware/ctrl/test/test_plat_phy.cpp" "$here/probe_tests_gstat_latch.inc" <<'PY'
import sys
from pathlib import Path
target, probes = Path(sys.argv[1]), Path(sys.argv[2])
text, tail = target.read_text(encoding="utf-8"), "\n}  // namespace\n"
if "R978Probe" not in text:
    if not text.endswith(tail):
        raise SystemExit("test_plat_phy.cpp does not end as expected")
    target.write_text(text[:-len(tail)] + probes.read_text(encoding="utf-8"), encoding="utf-8")
PY
run probe-plat "$PROBE" python3 "$here/probe_plat.py" --repo "$PROBE" --work "$OUT/probe-plat" --spec "$here/probes_plat.json"
run probe-aecp-header "$PROBE" python3 "$here/probe_aecp_header.py" --repo "$PROBE" --work "$OUT/probe-aecp"
# The 100 Mb/s latency pair left unapplied in the plane (ingress and egress): do the switching runs notice?
python3 -I - "$PROBE" <<'PY'
import sys
from pathlib import Path
root = Path(sys.argv[1]) / "hdl/ieee8021as/gptp_plane"
edits = (("KL_gptp_shadow.sv",
          "assign ts_arr_corr_w = phc_ns_i - ((MII_SWITCH_P && mii_i) ? 64'(INGRESS_LAT_MII_NS_P) : 64'(INGRESS_LAT_NS_P));",
          "assign ts_arr_corr_w = phc_ns_i - 64'(INGRESS_LAT_NS_P);"),
         ("KL_gptp_txret.sv",
          "      longint'(TXTS_CORR_MII_NS_C) - longint'(EGRESS_LAT_MII_NS_P);",
          "      longint'(TXTS_CORR_MII_NS_C) - longint'(EGRESS_LAT_NS_P);"))
for name, old, new in edits:
    text = (root / name).read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise SystemExit(f"{name}: the probe's text occurs {text.count(old)} times")
    (root / name).write_text(text.replace(old, new), encoding="utf-8")
PY
run probe-mii-latency-pair-unapplied "$PROBE/tb/verilator/gptp_txts" make run-switch
git -C "$PROBE" checkout -- hdl/ieee8021as/gptp_plane/KL_gptp_shadow.sv hdl/ieee8021as/gptp_plane/KL_gptp_txret.sv
echo "done: logs in $OUT"
