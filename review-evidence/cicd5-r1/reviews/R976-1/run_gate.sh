#!/usr/bin/env bash
# Run one named gate command inside a checkout, recording its log and exit status.
#
#   run_gate.sh CHECKOUT RECEIPT_DIR NAME COMMAND...
#
# Input: a checkout directory, a receipt directory, a receipt name and the command.
# Output: RECEIPT_DIR/NAME.log (stdout and stderr) and RECEIPT_DIR/NAME.rc ("rc=N seconds=S").
# Exit status is the command's own.
set -euo pipefail
if [ "$#" -lt 4 ]; then
  echo "usage: run_gate.sh CHECKOUT RECEIPT_DIR NAME COMMAND..." >&2
  exit 2
fi
checkout="$1" receipts="$2" name="$3"
shift 3
mkdir -p "$receipts"
cd "$checkout"
start=$SECONDS
status=0
PYTHONDONTWRITEBYTECODE=1 "$@" > "$receipts/$name.log" 2>&1 || status=$?
echo "rc=$status seconds=$((SECONDS - start))" > "$receipts/$name.rc"
exit "$status"
