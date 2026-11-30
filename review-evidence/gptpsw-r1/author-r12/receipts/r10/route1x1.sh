#!/bin/bash
# route1x1.sh CLONE OUT: the 1x1/1if --sw-gptp route, best of three placement directives (the 2026-10-30 rule: the gate
# is #818's floor, WNS >= +0.030 ns and WHS >= 0 with no failing endpoint, at every signoff corner, on the best of the
# three), serial, one Vivado slot (vivado-slot.sh, VIVADO_MIN_GB=35). Each route's receipt by route_receipt.py; after it
# only the bitstream, the reports and the logs stay, each removal logged in disk-cleanup.log before it runs. Stops if
# /data falls under 12 GB or the lane's scratch over 9 GB.
set -u
C=$1 O=$2; T=$VALIDATION_STORAGE/gptpsw-int/tools; LOG=$MANAGEMENT/2026-09-23/disk-cleanup.log
STEM=endstation_ax7101_1x1_tdm8
mkdir -p $O
room() { free=$(df --output=avail -BG /data | tail -1 | tr -dc 0-9); used=$(du -s -BG $VALIDATION_STORAGE/gptpsw-int | cut -f1 | tr -dc 0-9)
  [ "$free" -lt 12 ] && { echo "STOP: /data at ${free} GB free"; return 1; }; [ "$used" -gt 9 ] && { echo "STOP: scratch at ${used} GB"; return 1; }; return 0; }
score() { python3 - "$1" <<'PY'
import re,sys
t=open(sys.argv[1]).read()
c=re.findall(r'^(\S+): WNS (-?[\d.]+) failing (\d+) WHS (-?[\d.]+) failing (\d+)', t, re.M)
if len(c)<4: print('none'); sys.exit()
w=min(float(x[1]) for x in c); h=min(float(x[3]) for x in c)
ok=w>=0.030 and h>=0 and all(x[2]=='0' and x[4]=='0' for x in c)
print(f"{'meets' if ok else 'under'} WNS {w:.3f} WHS {h:.3f}")
PY
}
W=$O/sw-$STEM
echo "HEAD $(git -C $C rev-parse HEAD) porcelain $(git -C $C status --porcelain | wc -l) start $(date +%T)"
[ -f $W/argv.txt ] || { bash $T/rprep.sh $C $W sw $STEM > $O/prep-sw-$STEM.log 2>&1 || { echo "PREP FAILED"; exit 1; }; echo "PREP done $(date +%T)"; }
for d in AltSpreadLogic_high ExtraTimingOpt ExtraPostPlacementOpt; do
  if [ -f $W/build_$d.rc ] && [ -s $O/route-sw-$STEM-$d.txt ]; then echo "ROUTE $d kept rc=$(cat $W/build_$d.rc)"; else
    room || exit 1
    VIVADO_MIN_GB=35 VIVADO_SLOTS=3 $MANAGEMENT/2026-09-23/vivado-slot.sh bash $T/rbuild.sh $C $W $d $STEM > $O/build-sw-$STEM-$d.log 2>&1
    echo "ROUTE $d rc=$? $(date +%T)"
    python3 $T/route_receipt.py $W/build_$d "$STEM --sw-gptp $d" > $O/route-sw-$STEM-$d.txt 2>&1
    B=$W/build_$d; mkdir -p $O/keep/sw-$STEM-$d; cp $B/gateware/*.bit $B/gateware/*.rpt $O/keep/sw-$STEM-$d/ 2>/dev/null
    for x in $B/gateware/*.dcp $B/gateware/*.cache $B/gateware/*.runs $B/gateware/*.hw $B/gateware/.Xil; do
      [ -e "$x" ] && $MANAGEMENT/2026-09-23/logged-rm.sh "gptpsw-int: a finished route's intermediate; bitstream and reports kept in $O/keep" "$x"
    done
  fi
  echo "SCORE 1x1-1if $d $(score $O/route-sw-$STEM-$d.txt)"
done
echo "END $(date +%T)"
