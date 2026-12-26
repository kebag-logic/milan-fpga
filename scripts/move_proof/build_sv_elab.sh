#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
#
# build_sv_elab.sh - build the sv-elab plugin at the commit sv_elab.pin names, against the Yosys on PATH.
#
#   scripts/move_proof/build_sv_elab.sh [DIRECTORY]
#
# DIRECTORY (default: the place tool_pins.sh looks, under $XDG_CACHE_HOME or ~/.cache) receives the source
# tree and slang.so. A build takes about a minute; set SV_ELAB_PLUGIN to the result if DIRECTORY is not the
# default. The plugin must be built against the same Yosys that loads it: CI's, as the tools stage checks.
set -Eeuo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
COMMIT="$(sed -n 's/^sv-elab //p' "$HERE/sv_elab.pin")"
OUT="${1:-${XDG_CACHE_HOME:-$HOME/.cache}/milan-fpga/sv-elab-$COMMIT}"
SOURCE="$OUT/source"

fetch() {  # the pinned commit and its submodules, in a fresh tree
  [ ! -e "$SOURCE" ] || { echo "$SOURCE exists: remove it or pick another DIRECTORY" >&2; exit 2; }
  git init -q "$SOURCE"
  # The submodule URLs are relative, so they resolve against this remote.
  git -C "$SOURCE" remote add origin https://github.com/povik/sv-elab
  git -C "$SOURCE" fetch -q --depth 1 origin "$COMMIT"
  git -C "$SOURCE" checkout -q --detach FETCH_HEAD
  git -C "$SOURCE" submodule -q update --init --recursive --depth 1
}

build() {
  command -v yosys-config > /dev/null \
    || { echo "no yosys-config on PATH: the plugin needs Yosys's headers" >&2; exit 2; }
  cmake -S "$SOURCE" -B "$SOURCE/_obj" > "$OUT/cmake.log"
  make -C "$SOURCE/_obj" -j "$(nproc)" > "$OUT/make.log"
  cp "$SOURCE/_obj/slang.so" "$OUT/slang.so"
}

mkdir -p "$OUT"
fetch
build
echo "built $OUT/slang.so (sv-elab $COMMIT, $(yosys -V))"
