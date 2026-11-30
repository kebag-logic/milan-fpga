#!/bin/sh
# Run a list of probe modes against one probe copy, several at once.
# Usage: probe_run.sh <probe-copy> <modes-file> <out-log> [jobs]
# Each line of <modes-file> is one +r982=<mode> argument value (see
# r982_probe_patch.py). Every run starts from reset in its own process, so no
# probe inherits another's state. The R982 lines are written to <out-log> in
# the order of <modes-file>.
set -eu
abspath() { echo "$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"; }
copy=$1; modes=$(abspath "$2"); out=$(abspath "$3"); jobs=${4:-8}
tmp=$(mktemp -d)
cd "$copy/tb/verilator/engine"
n=0
while read -r m; do
  n=$((n+1)); printf '%05d %s\n' "$n" "$m"
done < "$modes" | xargs -P "$jobs" -L 1 sh -c \
  './obj_dir/Vengine_sim "+r982=$2" > "$0/$1.out" 2>&1; echo "rc $?" >> "$0/$1.out"' "$tmp"
: > "$out"
for f in $(ls "$tmp" | sort); do
  grep -E '^R982 |^rc [1-9]' "$tmp/$f" | grep -v '^R982 done' >> "$out" || true
done
rm -rf "$tmp"
