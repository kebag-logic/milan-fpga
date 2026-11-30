#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Probe P1: the bash semantics run_job.sh's EXIT guard depends on.
# Each case runs a tiny script carrying the guard line verbatim and prints its
# exit status, so a reader can compare against the expected column.
# Usage: p1_exit_guard_semantics.sh   (needs only bash; prints a table)
guard='trap '"'"'(($? != 1)) || exit 3'"'"' EXIT'
run() { # $1 expected, $2 label, $3 body
	local rc=0
	bash -c "set -euo pipefail; $guard; $3" 2>/dev/null || rc=$?
	printf '%-4s %-4s %s\n' "$1" "$rc" "$2"
}
echo "exp  got  case"
run 0 "normal end" ":"
run 2 "exit 2" "exit 2"
run 4 "exit 4" "exit 4"
run 5 "exit 5" "exit 5"
run 3 "set -e failure of false (status 1)" "false"
run 3 "set -e failure of mkdir (status 1)" "mkdir /proc/nope/x"
run 3 "unbound variable under set -u" 'echo "$nope"'
run 3 "explicit exit 1 with guard" "exit 1"
run 1 "exit 1 after trap - EXIT" "trap - EXIT; exit 1"
run 2 "command failing with status 2 (not remapped)" "ls /nonexistent-dir-xyz"
run 3 "echo to closed stderr inside || function" 'u(){ echo hi >&2; exit 2; }; exec 2>&-; [[ 1 -eq 0 ]] || u'
run 3 "echo to /dev/full inside || group" 'exec 2>/dev/full; [[ 1 -eq 0 ]] || { echo hi >&2; exit 2; }'
# Subshell: is the guard inherited by ( ... ) &?  Expect 1 (not inherited).
run 1 "(set -e; false) & seen by wait: 1 means the guard is not inherited" 'rc=0; (set -e; false) & wait $! || rc=$?; trap - EXIT; exit $rc'
run 143 "SIGTERM to the script before an INT/TERM trap, last status 1" 'false || :; (exit 1) || :; kill -TERM $$; sleep 1'
