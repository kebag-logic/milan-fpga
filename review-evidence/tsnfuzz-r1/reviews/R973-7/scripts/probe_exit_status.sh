#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Probe the fuzz job's exit statuses (docs/FUZZING.md, Run table and Stops,
# C2 and C3) for cases outside libFuzzer's own findings.
#
# Usage: probe_exit_status.sh CHECKOUT WARM ROOT
#   CHECKOUT  a checkout whose fuzz/run_job.sh is probed
#   WARM      a FUZZ_WORK that a finished job at this checkout already built
#   ROOT      an empty scratch directory for this probe's FUZZ_WORK copies
# Cases:
#   E1  FUZZ_WORK names a regular file, so the script cannot create its tree
#   E2  FUZZ_WORK is a directory the script cannot write into
#   E3  the job log cannot be written after a successful setup
#   S1  a stand-in libFuzzer writes a slow-unit- input and reports an
#       interruption (status 72)
#   S2  a stand-in libFuzzer writes a slow-unit- input and exits 0
# The table says status 1 means a finding with a crash-, leak- or oom- input,
# so E1 to E3 should not give 1; Stops C3 counts any input against a stop.
set -uo pipefail
checkout=$1 warm=$2 root=$3
job=$checkout/fuzz/run_job.sh
mkdir -p "$root"

status() { local rc=0; "$@" >/dev/null 2>"$root/last.err" || rc=$?; echo "$rc"; }

touch "$root/plainfile"
echo "E1 FUZZ_WORK is a regular file: exit $(FUZZ_WORK=$root/plainfile status "$job" adp 1 2); stderr: $(tr '\n' ' ' <"$root/last.err")"

mkdir -p "$root/readonly" && chmod 555 "$root/readonly"
echo "E2 FUZZ_WORK not writable: exit $(FUZZ_WORK=$root/readonly status "$job" adp 1 2); stderr: $(tr '\n' ' ' <"$root/last.err")"
chmod 755 "$root/readonly"

cp -a "$warm" "$root/e3"
touch "$root/e3/logs/adp-9.log" && chmod 444 "$root/e3/logs/adp-9.log"
echo "E3 log not writable after setup: exit $(FUZZ_WORK=$root/e3 status "$job" adp 9 2); stderr: $(tr '\n' ' ' <"$root/last.err"); artifacts of the run: $(ls "$root/e3/artifacts/adp" | wc -l)"
chmod 644 "$root/e3/logs/adp-9.log"

for case in S1:72 S2:0; do
	name=${case%%:*} code=${case##*:}
	w=$root/$name
	cp -a "$warm" "$w"
	f=$w/build/fuzz_adp
	printf '#!/usr/bin/env bash\nfor a; do case $a in -artifact_prefix=*) p=${a#-artifact_prefix=};; esac; done\necho x >"${p}slow-unit-standin"\nexit %s\n' "$code" >"$f"
	chmod +x "$f"
	touch -d '+1 hour' "$f"
	rc=$(FUZZ_WORK=$w status "$job" adp 11 2)
	echo "$name stand-in writes slow-unit- and exits $code: exit $rc; run inputs: $(ls "$w/artifacts/adp" | tr '\n' ' ')"
done
