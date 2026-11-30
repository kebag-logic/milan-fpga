#!/usr/bin/env bash
# vchain.sh - start the Vivado drive (vdrive2if.sh) once the evidence drive has finished, so the lane never runs more
# than 8 jobs: Vivado comes last (scratch tooling, not in the repository).
set -u
T=$VALIDATION_STORAGE/mac2
until grep -q '^ALL DONE' "$T/ev/queue.out" 2>/dev/null; do sleep 60; done
echo "evidence done; drive starts $(date -Iseconds)" >> "$T/viv/drive.out"
exec bash "$T/scripts/vdrive2if.sh"
