#!/usr/bin/env bash
# r982_repro.sh: reproduce R982-1 F1 (one-octet frame after an accepted Announce) at the round-2 head with
# the external reviewer's own probe tools, read-only from their packet; every write goes to this scratch.
set -euo pipefail
export CCACHE_DIR=$VALIDATION_STORAGE/gptp116-a881-scratch/r982/ccache R982_VERILATOR=/usr/bin/verilator R982_VJOBS=8
sh $REVIEWS/gptp116-r982-1-packet/scripts/probe_build.sh $VALIDATION_STORAGE/gptp116-a881-scratch/r982/tree-head $VALIDATION_STORAGE/gptp116-a881-scratch/r982/probe-head $VALIDATION_STORAGE/gptp116-a881-scratch/r982/build-head.log
sh $REVIEWS/gptp116-r982-1-packet/scripts/probe_run.sh $VALIDATION_STORAGE/gptp116-a881-scratch/r982/probe-head $REVIEWS/gptp116-r982-1-packet/probes/modes-runt.txt $VALIDATION_STORAGE/gptp116-a881-scratch/r982/runt-head-2e7a14c.log 8
