#!/usr/bin/env bash
# ident_soc.sh TREE_ROOT OUT_DIR - the SoC generations of the identity comparison (ident.sh's ledger first), with the
# flags plat_ledger.py passes: --entity-gen-dir and --no-compile-software; the --sw-gptp build without --fabric-gptp.
set -u
R=$1
O=$2
PY=$WORKSPACE_HOME/litex-milan/venv/bin/python3
export PYTHONHASHSEED=0
cd "$R" || exit 2
st=0
for cfg in endstation_ax7101_1x1_tdm8 endstation_ax7101_8x8; do
  argv=$("$PY" -B -c "import sys; sys.path.insert(0, 'sw/builder'); import endstation_builder as eb; \
print(' '.join(eb.emit_soc_argv(eb.load_config('configs/$cfg.yaml'))))")
  argv="$argv --entity-gen-dir $R/configs/generated/$cfg --no-compile-software"
  echo "$argv" > "$O/logs/soc-$cfg.argv"
  # shellcheck disable=SC2086 - the argv is the builder's own flag list
  "$PY" -B sw/litex/milan_soc.py $argv --output-dir "$O/soc/$cfg" > "$O/logs/soc-$cfg.log" 2>&1
  rc=$?; echo "soc $cfg all-fabric rc=$rc"; [ $rc -eq 0 ] || st=1
done
elf="$O/ledger/8x8-if1-gptp/ctrl_app.elf"
argv=$("$PY" -B -c "import sys; sys.path.insert(0, 'sw/builder'); import endstation_builder as eb; \
c = eb.with_placement(eb.load_config('configs/endstation_ax7101_8x8.yaml'), 'split'); \
a = [x for x in eb.emit_soc_argv(c) if x != '--fabric-gptp']; i = a.index('--ctrl-firmware'); a[i + 1] = '$elf'; \
print(' '.join(a))")
argv="$argv --sw-gptp --entity-gen-dir $R/configs/generated/endstation_ax7101_8x8 --no-compile-software"
echo "$argv" > "$O/logs/soc-8x8-split-sw-gptp.argv"
# shellcheck disable=SC2086 - the argv is the builder's own flag list
"$PY" -B sw/litex/milan_soc.py $argv --output-dir "$O/soc/8x8-split-sw-gptp" > "$O/logs/soc-8x8-split-sw-gptp.log" 2>&1
rc=$?; echo "soc 8x8 split sw-gptp rc=$rc"; [ $rc -eq 0 ] || st=1
git -C "$R" status --porcelain > "$O/logs/tree-status-after-soc.txt"
exit $st
