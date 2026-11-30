#!/usr/bin/env bash
# unit.sh <name> <log> <command...>: run one long command as the systemd user
# unit milan-gptp116-a881-<name> at CPUWeight 1000 (raised by the manager, 11-30 07:15), its output in <log> and its
# exit status in <log>.rc. Poll with: systemctl --user is-active <unit>.
set -euo pipefail
name=$1 log=$2; shift 2
unit=milan-gptp116-a881-$name
systemd-run --user --quiet --unit="$unit" --property=CPUWeight=1000 \
  --working-directory="$PWD" --setenv=PATH="$PATH" --setenv=HOME="$HOME" \
  /usr/bin/bash -c 'rc=0; "$@" > "$0" 2>&1 || rc=$?; echo $rc > "$0.rc"' "$log" "$@"
echo "$unit"
