#!/usr/bin/env bash
# ident_soc.sh TREE_ROOT OUT_DIR - the SoC generations of the identity comparison (ident.sh's ledger first), with the
# flags plat_ledger.py passes: --entity-gen-dir and --no-compile-software. Each shape at its config's own placement
# (a split one on the ledger's linked one-interface image of that shape), each shape forced all-fabric, and the 8x8
# split SoC built --sw-gptp on the ledger's gPTP image (without --fabric-gptp).
set -u
R=$1
O=$2
PY=$WORKSPACE_HOME/litex-milan/venv/bin/python3
export PYTHONHASHSEED=0
cd "$R" || exit 2
st=0
gen() {   # name, then the python expression of the argv list `a` built from eb and the config `c`
  local name=$1 expr=$2 argv rc
  argv=$("$PY" -B -c "import sys; sys.path.insert(0, 'sw/builder'); import endstation_builder as eb; $expr; \
print(' '.join(a))") || { echo "soc $name argv FAIL"; st=1; return; }
  echo "$argv" > "$O/logs/soc-$name.argv"
  # shellcheck disable=SC2086 - the argv is the builder's own flag list
  "$PY" -B sw/litex/milan_soc.py $argv --output-dir "$O/soc/$name" > "$O/logs/soc-$name.log" 2>&1
  rc=$?; echo "soc $name rc=$rc"; [ $rc -eq 0 ] || st=1
}
fw() {   # the argv `a` with --ctrl-firmware on the ledger's image at point $1
  echo "i = a.index('--ctrl-firmware') if '--ctrl-firmware' in a else -1
if i >= 0: a[i + 1] = '$O/ledger/$1/ctrl_app.elf'"
}
for cfg in endstation_ax7101_1x1_tdm8 endstation_ax7101_8x8; do
  case $cfg in *1x1*) pt=1x1-if1 ;; *) pt=8x8-if1 ;; esac
  extra=" + ['--entity-gen-dir', '$R/configs/generated/$cfg', '--no-compile-software']"
  gen "$cfg-config" "c = eb.load_config('configs/$cfg.yaml'); a = eb.emit_soc_argv(c)$extra
$(fw $pt)"
  gen "$cfg-all-fabric" "c = eb.with_placement(eb.load_config('configs/$cfg.yaml'), 'all-fabric'); \
a = eb.emit_soc_argv(c)$extra"
done
gen "8x8-split-sw-gptp" "c = eb.with_placement(eb.load_config('configs/endstation_ax7101_8x8.yaml'), 'split'); \
a = [x for x in eb.emit_soc_argv(c) if x != '--fabric-gptp'] + ['--sw-gptp', '--entity-gen-dir', \
'$R/configs/generated/endstation_ax7101_8x8', '--no-compile-software']
$(fw 8x8-if1-gptp)"
git -C "$R" status --porcelain > "$O/logs/tree-status-after-soc.txt"
exit $st
