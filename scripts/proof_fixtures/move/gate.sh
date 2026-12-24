#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# The gate script of a move_proof.sh fixture checkout, standing in for syn/yosys/run.sh.
# --emit TOP prints the record of every file under rtl/, in name order, plus record.extra;
# --roms DIR copies the checkout's roms/ images there (none when it has no roms/);
# --list prints the checkout's tops file (default: p).
set -euo pipefail
root="$(cd "$(dirname "$0")" && pwd -P)"
case "${1:-}" in
  --emit)
    printf 'top=%s\ndefine=SYNTHESIS\n' "$2"
    if [ -f "$root/record.extra" ]; then sed "s#@ROOT@#$root#g" "$root/record.extra"; fi
    for file in "$root"/rtl/*.sv; do printf 'src=%s\n' "$file"; done
    ;;
  --roms)
    if [ -d "$root/roms" ]; then cp "$root"/roms/* "$2/"; fi
    ;;
  --list)
    if [ -f "$root/tops" ]; then cat "$root/tops"; else echo p; fi
    ;;
  *)
    echo "usage: gate.sh --emit TOP | --roms DIRECTORY | --list" >&2
    exit 2
    ;;
esac
