#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# The gate script of a move_proof.sh fixture checkout, standing in for syn/yosys/run.sh.
# --emit TOP prints the record of every file under rtl/, in name order, plus record.extra;
# --roms DIR [--config NAME] copies the checkout's roms/ images there (none when it has no roms/), or, when
#   the checkout has a roms.list, does what each of its lines says: "copy SOURCE NAME" copies roms/SOURCE to
#   NAME, "link TARGET NAME" makes NAME a symbolic link to TARGET. A line "// image NAME TEXT" in rtl/p.sv
#   then writes TEXT as the image NAME, standing in for a generator that reads the RTL. images.bind, when
#   copied, binds images to top parameters. NAME of --config is accepted and changes nothing;
# --list prints the checkout's tops file (default: p).
set -euo pipefail
root="$(cd "$(dirname "$0")" && pwd -P)"

copy_images() {  # <directory>
  if [ -f "$root/roms.list" ]; then
    while read -r verb source name; do
      case "$verb" in
        copy) cp "$root/roms/$source" "$1/$name" ;;
        link) ln -s "$source" "$1/$name" ;;
        *) echo "gate.sh: roms.list: $verb is neither copy nor link" >&2; exit 2 ;;
      esac
    done < "$root/roms.list"
  elif [ -d "$root/roms" ]; then
    cp "$root"/roms/* "$1/"
  fi
  if [ -f "$root/rtl/p.sv" ]; then
    sed -n 's#^// image \([^ ]*\) \(.*\)$#\1 \2#p' "$root/rtl/p.sv" | while read -r name text; do
      printf '%s\n' "$text" > "$1/$name"
    done
  fi
}

case "${1:-}" in
  --emit)
    printf 'top=%s\ndefine=SYNTHESIS\n' "$2"
    if [ -f "$root/record.extra" ]; then sed "s#@ROOT@#$root#g" "$root/record.extra"; fi
    for file in "$root"/rtl/*.sv; do printf 'src=%s\n' "$file"; done
    ;;
  --roms)
    [ "$#" = 2 ] || { [ "$#" = 4 ] && [ "$3" = --config ]; } || { echo "usage: gate.sh --roms DIRECTORY [--config NAME]" >&2; exit 2; }
    copy_images "$2"
    ;;
  --list)
    if [ -f "$root/tops" ]; then cat "$root/tops"; else echo p; fi
    ;;
  *)
    echo "usage: gate.sh --emit TOP | --roms DIRECTORY [--config NAME] | --list" >&2
    exit 2
    ;;
esac
