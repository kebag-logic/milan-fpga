#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Probe the documented rule that a stop after libFuzzer has ended does not
# change the job's status. A stand-in libFuzzer (installed over the built
# binary, newer than its inputs so the build leaves it) exits 1 with no
# artifact, which is exit 3; a watcher it leaves behind sends SIGTERM to the
# job script as soon as the stand-in has exited. Prints the status of each
# of 10 jobs: 3 everywhere supports the rule, any 5 falsifies it.
#
# Usage: probe_late_stop.sh CHECKOUT WORK
#   WORK  a FUZZ_WORK built from CHECKOUT/fuzz that may be overwritten
set -u
checkout=$1
work=$2
cat >"$work/build/fuzz_adp" <<'EOF'
#!/usr/bin/env bash
# Stand-in libFuzzer: no artifact, exit 1; then the watcher stops the job.
me=$$
job=$PPID
( while kill -0 "$me" 2>/dev/null; do :; done; kill -TERM "$job" ) >/dev/null 2>&1 &
exit 1
EOF
chmod +x "$work/build/fuzz_adp"
touch -d '+1 hour' "$work/build/fuzz_adp"
statuses=()
for i in $(seq 1 10); do
	FUZZ_WORK=$work env --default-signal=INT bash "$checkout/fuzz/run_job.sh" adp 31 2 2>>"$work/late-stderr.log"
	statuses+=("$?")
done
echo "late stop after a no-artifact exit 1 (documented 3): ${statuses[*]}"
sort "$work/late-stderr.log" | uniq -c | sed "s|$work|WORK|g"
