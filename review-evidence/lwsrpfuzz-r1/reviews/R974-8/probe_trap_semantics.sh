#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Reviewer probe of the bash behaviour fuzz/run_job.sh's EXIT guard relies on:
# T1 a non-1 exit keeps its status through the trap; T2 a set -e failure with
# status 1 becomes 3; T3 a ( ) subshell does not run the parent's EXIT trap;
# T4 lifting the trap lets exit 1 through; T5 an unbound variable under set -u.
# Usage: bash probe_trap_semantics.sh
g='trap '"'"'(($? != 1)) || exit 3'"'"' EXIT'
run() { bash -c "$2"; echo "$1 status $?"; }
run "T1 exit 4:" "set -euo pipefail; $g; exit 4"
run "T1 exit 0:" "set -euo pipefail; $g; exit 0"
run "T2 set -e false:" "set -euo pipefail; $g; false; exit 0"
run "T2 mkdir fail:" "set -euo pipefail; $g; mkdir /proc/nosuch/x 2>/dev/null; exit 0"
run "T3 subshell (exit 1) -> rc:" "set -euo pipefail; $g; rc=0; (exit 1) || rc=\$?; echo \"   inner rc \$rc\"; exit 0"
run "T4 trap - EXIT; exit 1:" "set -euo pipefail; $g; trap - EXIT; exit 1"
run "T5 unbound variable:" "set -euo pipefail; $g; echo \$nosuch"
run "T6 command not found:" "set -euo pipefail; $g; nosuchcommand_xyz 2>/dev/null"
