#!/usr/bin/env bash
# vdrive2if.sh: the three directives, serial. Each waits behind #1032's composed builds (autoneg-a870's gbuild.sh)
# and lane gptpsw's routes (rbuild.sh), both clear for a settle window so a build queued behind theirs goes first,
# then takes a vivado slot with MemAvailable >= 35 GB. /data under 15 GB free stops the drive. After each route its
# reports are kept and its checkpoints removed (logged first), so the scratch stays under 4 GB.
set -u
T=$VALIDATION_STORAGE/mac2
AHEAD='autoneg-a870/tools/gbuild.sh|gptpsw-int/tools/rbuild.sh'
clear_for() {   # both lanes' builds absent for $1 seconds in a row
  local n=0
  while [ "$n" -lt "$1" ]; do
    if pgrep -f "$AHEAD" > /dev/null; then n=0; else n=$((n + 30)); fi
    sleep 30
  done
}
for D in ExtraPostPlacementOpt AltSpreadLogic_high ExtraTimingOpt; do
  clear_for 300
  free=$(df --output=avail -BG /data | tail -1 | tr -dc 0-9)
  if [ "$free" -lt 15 ]; then echo "STOP: /data ${free} GB free before $D $(date -Iseconds)" >> "$T/viv/drive.out"; exit 1; fi
  echo "$D start $(date -Iseconds), /data ${free} GB free" >> "$T/viv/drive.out"
  VIVADO_MIN_GB=35 $MANAGEMENT/2026-09-23/vivado-slot.sh \
    bash "$T/scripts/vbuild2if.sh" "$D" > "$T/viv/build_$D.log" 2>&1
  echo "$D rc=$? $(date -Iseconds)" >> "$T/viv/drive.out"
  G=$T/viv/build_$D/gateware
  if ls "$G"/*.dcp > /dev/null 2>&1; then
    $MANAGEMENT/2026-09-23/logged-rm.sh \
      "mac2-a874: Vivado checkpoints of the finished 8x8/2if $D route; reports, logs and bitstream kept; cap 4 GB" \
      "$G"/*.dcp
  fi
done
echo "DRIVE DONE $(date -Iseconds)" >> "$T/viv/drive.out"
