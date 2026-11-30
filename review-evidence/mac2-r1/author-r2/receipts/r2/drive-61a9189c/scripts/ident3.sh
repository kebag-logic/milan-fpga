#!/usr/bin/env bash
# ident3.sh - the one-interface identity proof of #962 round 2 against lane gptpsw's merged head (base worktree base2) (scratch tooling,
# not in the repository). Generates every output of round 1's method (ident.sh, then ident_soc.sh) for the base tree
# and the lane's head, compares them (ident_cmp.py), then runs the negative control in place on the head's outputs:
# four planted changes (an ELF byte, a Verilog statement, a header tree line, a clock-group net) must each be flagged,
# then each file is restored from its save and the comparison re-run.
# Outputs: $T/ident3/{base,head}/, $T/ident3/*.out; the saves $T/ident3/ctl-save are removed at the end (logged first).
set -euo pipefail
T=$VALIDATION_STORAGE/mac2
S=$T/scripts
BASE=$T/base2
HEAD=$LANES/962-mac2
O=${IDENT_OUT:-$T/ident3}   # one directory per proven head
mkdir -p "$O"
[ ! -e "$O/base" ] && [ ! -e "$O/head" ] || { echo "ident3: $O/base or $O/head exists; refusing" >&2; exit 2; }
for side in base head; do
  root=$BASE; [ "$side" = head ] && root=$HEAD
  ( nice -n 10 bash "$S/ident.sh" "$root" "$O/$side" > "$O/$side.out" 2>&1 || true
    nice -n 10 bash "$S/ident_soc.sh" "$root" "$O/$side" > "$O/${side}_soc.out" 2>&1; echo "exit $?" >> "$O/${side}_soc.out" ) &
done
wait
python3 -I "$S/ident_cmp.py" "$O/base" "$O/head" "$BASE" "$HEAD" > "$O/final.out" 2>&1 && rc=0 || rc=$?
echo "final exit $rc" >> "$O/final.out"
# the negative control, in place (the comparator normalises only the output directory it is given): four files of
# the head's outputs saved, each planted, the comparison run, each restored and checked byte-equal to its save
ELF=ledger/8x8-if1/ctrl_app.elf
V8=soc/endstation_ax7101_8x8-config/gateware/alinx_ax7101.v
V1=soc/endstation_ax7101_1x1_tdm8-config/gateware/alinx_ax7101.v
XDC=ledger/endstation_ax7101_1x1_tdm8/split-soc/mapped/soc/gateware/alinx_ax7101.xdc
SAVE=$O/ctl-save
mkdir -p "$SAVE"
for f in $ELF $V8 $V1 $XDC; do cp -a "$O/head/$f" "$SAVE/$(echo "$f" | tr / _)"; done
printf '\xff' | dd of="$O/head/$ELF" bs=1 seek=4096 conv=notrunc status=none
sed -i '0,/^assign /s//assign \/* planted *\/ /' "$O/head/$V8"
sed -i '0,/├/s//├ planted/' "$O/head/$V1"
sed -i '0,/get_nets /s//get_nets planted_/' "$O/head/$XDC"
for f in $ELF $V8 $V1 $XDC; do
  if cmp -s "$O/head/$f" "$SAVE/$(echo "$f" | tr / _)"; then echo "ident3: the plant in $f did not take" >&2; exit 3; fi
done
python3 -I "$S/ident_cmp.py" "$O/base" "$O/head" "$BASE" "$HEAD" > "$O/control.out" 2>&1 && crc=0 || crc=$?
echo "control exit $crc (must be 1)" >> "$O/control.out"
for f in $ELF $V8 $V1 $XDC; do
  cp -a "$SAVE/$(echo "$f" | tr / _)" "$O/head/$f"
  cmp "$O/head/$f" "$SAVE/$(echo "$f" | tr / _)"
done
$MANAGEMENT/2026-09-23/logged-rm.sh \
  "mac2-a874: ident3.sh's saved copies of four identity outputs, restored and checked" "$SAVE"
python3 -I "$S/ident_cmp.py" "$O/base" "$O/head" "$BASE" "$HEAD" > "$O/after-control.out" 2>&1 && arc=0 || arc=$?
echo "ident3 done $(date -Iseconds) final $rc control $crc after-restore $arc" >> "$O/final.out"
