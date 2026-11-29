#!/usr/bin/env bash
# Scratch probe (not committed): plants beyond the reviewers' in each
# importer, one rule each; KILLED means --self-test failed.
# Usage: extra_importer_mutants.sh IMPORTER WORK name|old|new ...
set -uo pipefail
src=$1 work=$2; shift 2; mkdir -p "$work"
for p in "$@"; do
  name=${p%%|*}; rest=${p#*|}; old=${rest%%|*}; new=${rest#*|}
  python3 -I -c 'import sys; s=open(sys.argv[1]).read(); assert s.count(sys.argv[2])==1, sys.argv[2]; open(sys.argv[4],"w").write(s.replace(sys.argv[2],sys.argv[3]))' "$src" "$old" "$new" "$work/$name.py" || { echo "$name NOT-APPLIED"; continue; }
  if python3 -I "$work/$name.py" --self-test >"$work/$name.log" 2>&1; then echo "$name SURVIVED"; else echo "$name KILLED: $(tail -1 "$work/$name.log")"; fi
done
