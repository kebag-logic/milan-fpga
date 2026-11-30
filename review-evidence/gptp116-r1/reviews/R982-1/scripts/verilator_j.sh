#!/bin/sh
# Wrapper around the pinned Verilator 5.050 ($PINNED_VERILATOR/verilator, or
# $R982_VERILATOR when set): forwards every argument, but
# replaces the build width given after "-j" (the suite passes "-j 0", all
# CPUs; the mutation arm "-j 4") with $R982_VJOBS (default 5), so that
# concurrent review builds stay inside the 16-job cap.
# $R982_VEXTRA, when set, is appended (the probe builds pass --public-flat-rw).
# Usage: make VERILATOR=/path/to/verilator_j.sh ...   or, for mutants.py,
#        a PATH directory whose `verilator` execs this file.
PIN=${R982_VERILATOR:-$PINNED_VERILATOR/verilator}
J=${R982_VJOBS:-5}
prev=""
for a in "$@"; do
  shift
  if [ "$prev" = "-j" ]; then a=$J; fi
  set -- "$@" "$a"
  prev=$a
done
# shellcheck disable=SC2086  # R982_VEXTRA is a flag list, split on purpose
exec "$PIN" "$@" $R982_VEXTRA
