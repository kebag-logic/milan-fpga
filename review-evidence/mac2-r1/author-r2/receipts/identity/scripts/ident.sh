#!/usr/bin/env bash
# ident.sh TREE_ROOT OUT_DIR - every generated output of the 1x1/1if and 8x8/1if images, for the byte-identity
# comparison of #962 round 1 (base e05f800a against the lane's head). Scratch tooling, not in the repository.
set -u
R=$1
O=$2
PY=$WORKSPACE_HOME/litex-milan/venv/bin/python3
export PYTHONHASHSEED=0
mkdir -p "$O/logs"
cd "$R" || exit 2
git -C "$R" rev-parse HEAD > "$O/logs/tree.txt"
st=0
for cfg in endstation_ax7101_1x1_tdm8 endstation_ax7101_8x8; do
  for pl in all-fabric split; do
    "$PY" -B sw/builder/endstation_builder.py "configs/$cfg.yaml" --placement "$pl" -o "$O/builder/$cfg-$pl" \
      > "$O/logs/builder-$cfg-$pl.log" 2>&1
    rc=$?; echo "builder $cfg $pl rc=$rc"; [ $rc -eq 0 ] || st=1
  done
done
"$PY" -B tb/verilator/ctrl_split_boot/plat_ledger.py --build-dir "$O/ledger" > "$O/logs/ledger.log" 2>&1
rc=$?; echo "ledger rc=$rc"; [ $rc -eq 0 ] || st=1
for cfg in endstation_ax7101_1x1_tdm8 endstation_ax7101_8x8; do
  argv=$("$PY" -B -c "import sys; sys.path.insert(0, 'sw/builder'); import endstation_builder as eb; \
print(' '.join(eb.emit_soc_argv(eb.load_config('configs/$cfg.yaml'))))")
  echo "$argv" > "$O/logs/soc-$cfg.argv"
  # shellcheck disable=SC2086 - the argv is the builder's own flag list
  "$PY" -B sw/litex/milan_soc.py $argv --output-dir "$O/soc/$cfg" > "$O/logs/soc-$cfg.log" 2>&1
  rc=$?; echo "soc $cfg all-fabric rc=$rc"; [ $rc -eq 0 ] || st=1
done
# the 8x8/1if image with gPTP in firmware: the split SoC built --sw-gptp on the ledger's linked gPTP image
elf=$(find "$O/ledger" -path '*8x8-if1-gptp*' -name '*.elf' | head -1)
argv=$("$PY" -B -c "import sys; sys.path.insert(0, 'sw/builder'); import endstation_builder as eb; \
c = eb.with_placement(eb.load_config('configs/endstation_ax7101_8x8.yaml'), 'split'); \
a = eb.emit_soc_argv(c); i = a.index('--ctrl-firmware'); a[i + 1] = '$elf'; print(' '.join(a))")
echo "$argv --sw-gptp" > "$O/logs/soc-8x8-split-sw-gptp.argv"
# shellcheck disable=SC2086 - the argv is the builder's own flag list
"$PY" -B sw/litex/milan_soc.py $argv --sw-gptp --output-dir "$O/soc/8x8-split-sw-gptp" \
  > "$O/logs/soc-8x8-split-sw-gptp.log" 2>&1
rc=$?; echo "soc 8x8 split sw-gptp rc=$rc (elf $elf)"; [ $rc -eq 0 ] || st=1
git -C "$R" status --porcelain > "$O/logs/tree-status-after.txt"
exit $st
