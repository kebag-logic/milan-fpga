#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# The gate script of a move_proof.sh fixture checkout, standing in for syn/yosys/run.sh.
# --emit TOP prints the record of every file under rtl/, in name order, plus record.extra;
# --roms DIR copies the checkout's roms/ images there (none when it has no roms/), or, when the checkout
#   has a roms.list, does what each of its lines says: "copy SOURCE NAME" copies roms/SOURCE to NAME,
#   "link TARGET NAME" makes NAME a symbolic link to TARGET; NAME is the rest of the line;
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
    if [ -f "$root/roms.list" ]; then
      while read -r verb source name; do
        case "$verb" in
          copy) cp "$root/roms/$source" "$2/$name" ;;
          link) ln -s "$source" "$2/$name" ;;
          *) echo "gate.sh: roms.list: $verb is neither copy nor link" >&2; exit 2 ;;
        esac
      done < "$root/roms.list"
    elif [ -d "$root/roms" ]; then
      cp "$root"/roms/* "$2/"
    fi
    ;;
  --list)
    if [ -f "$root/tops" ]; then cat "$root/tops"; else echo p; fi
    ;;
  *)
    echo "usage: gate.sh --emit TOP | --roms DIRECTORY | --list" >&2
    exit 2
    ;;
esac
