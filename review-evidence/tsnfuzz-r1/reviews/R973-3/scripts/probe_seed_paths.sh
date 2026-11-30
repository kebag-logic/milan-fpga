#!/usr/bin/env bash
# Run make_seeds into a short and a 500-character output directory and compare
# the seed names written, to see how it treats a path past SEED_PATH_MAX (512).
# Usage: probe_seed_paths.sh BUILD_DIR WORK
set -uo pipefail
build=$1 work=$2
rm -rf "$work"; mkdir -p "$work"
short=$work/s
"$build/make_seeds" "$short"; echo "short dir: rc=$? seeds=$(find "$short" -type f | wc -l)"
# Components of 49 characters, so that no single name passes NAME_MAX.
long=$work
while ((${#long} < 450)); do long=$long/$(printf 'd%.0s' $(seq 49)); done
long=$long/$(printf 'e%.0s' $(seq $((500 - ${#long} - 1))))
mkdir -p "$(dirname "$long")"
echo "long dir length ${#long}"
"$build/make_seeds" "$long"; echo "long dir: rc=$? seeds=$(find "$long" -type f | wc -l)"
echo "adp names, long dir: $(ls "$long/adp" | paste -sd' ')"
echo "acmp names, long dir: $(ls "$long/acmp" | paste -sd' ')"
