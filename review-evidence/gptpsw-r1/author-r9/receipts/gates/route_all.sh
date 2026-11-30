#!/bin/bash
# route_all.sh CLONE OUT: the routes of step 4, serial, one Vivado slot (vivado-slot.sh, VIVADO_MIN_GB=35): --sw-gptp at
# 8x8/1if with three placement directives, then 1x1/1if with three; then the plane (the product recipe as it is) at
# 8x8/1if and 1x1/1if with one directive each, the A images beside the B ones and the area they are compared with.
# Each route's receipt is written by route_receipt.py; after it, only the bitstream, the reports and the logs stay:
# each removal is logged in disk-cleanup.log before it runs. Stops if /data falls under 12 GB free.
set -u
C=$1 O=$2; T=$VALIDATION_STORAGE/gptpsw-int/tools; LOG=$MANAGEMENT/2026-09-23/disk-cleanup.log
mkdir -p $O
D3="ExtraPostPlacementOpt AltSpreadLogic_high ExtraTimingOpt"
route() { stem=$1 mode=$2 dirs=$3; W=$O/$mode-$stem
  bash $T/rprep.sh $C $W $mode $stem > $O/prep-$mode-$stem.log 2>&1 || { echo "PREP $mode $stem FAILED"; tail -5 $O/prep-$mode-$stem.log; return 1; }
  echo "PREP $mode $stem done $(date +%T): $(grep 'image plan' $O/prep-$mode-$stem.log | cut -c1-160)"
  for d in $dirs; do
    free=$(df --output=avail -BG /data | tail -1 | tr -dc 0-9); [ "$free" -lt 12 ] && { echo "STOP: /data at ${free} GB free"; return 2; }
    VIVADO_MIN_GB=35 VIVADO_SLOTS=3 $MANAGEMENT/2026-09-23/vivado-slot.sh bash $T/rbuild.sh $C $W $d $stem > $O/build-$mode-$stem-$d.log 2>&1
    echo "ROUTE $mode $stem $d rc=$? $(date +%T)"
    python3 $T/route_receipt.py $W/build_$d "$stem --$mode $d" > $O/route-$mode-$stem-$d.txt 2>&1
    B=$W/build_$d; mkdir -p $O/keep/$mode-$stem-$d
    cp $B/gateware/*.bit $B/gateware/*.rpt $O/keep/$mode-$stem-$d/ 2>/dev/null
    for x in $B/gateware/*.dcp $B/gateware/*.cache $B/gateware/*.runs $B/gateware/*.hw $B/gateware/.Xil; do
      [ -e "$x" ] && { echo "$(date -Is) rm -rf $x (gptpsw-int: a finished route's intermediate; bitstream and reports kept in $O/keep)" >> $LOG; rm -rf "$x"; }
    done
  done
}
echo "HEAD $(git -C $C rev-parse HEAD) start $(date +%T)"
route endstation_ax7101_8x8 sw "$D3"
route endstation_ax7101_1x1_tdm8 sw "$D3"
route endstation_ax7101_8x8 plane ExtraPostPlacementOpt
route endstation_ax7101_1x1_tdm8 plane ExtraPostPlacementOpt
echo "END $(date +%T)"
