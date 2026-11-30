#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Further probes of fuzz/run_job.sh at the reviewed head.
#
# Usage: probe_misc.sh CHECKOUT SCRATCH BUILT_WORK [skip-early]
#   CHECKOUT    the reviewed checkout
#   SCRATCH     an empty scratch directory for this probe's trees
#   BUILT_WORK  a FUZZ_WORK already built from CHECKOUT/fuzz
# Cases:
#   early    SIGTERM sent 0 to 30 ms after the job starts: the documented exit
#            is 5 "at any point"; any other status shows a window before the
#            trap is installed.
#   timeout  the job under `timeout 3`, once waiting for the lock and once
#            while libFuzzer runs: the command exits 124 and leaves nothing.
#   other    a FUZZ_WORK configured from another checkout is refused (exit 3).
#   symlink  the checkout reached through a symlink, built by the documented
#            manual commands run from that path, then run by run_job.sh.
#   classify a stand-in libFuzzer (a script installed as the built binary,
#            newer than its inputs so the build leaves it) that writes a
#            crash, timeout or no artifact, or exits 0.
set -u
checkout=$1
scratch=$2
built=$3
job=$checkout/fuzz/run_job.sh
mkdir -p "$scratch"

[[ ${4:-} == skip-early ]] && skip_early=true || skip_early=false
$skip_early || {
echo "== early: SIGTERM soon after start (status counts)"
for delay in 0 0.001 0.002 0.005 0.01 0.02 0.03; do
	statuses=()
	for i in 1 2 3 4 5; do
		FUZZ_WORK=$built env --default-signal=INT bash "$job" adp 21 30 2>/dev/null &
		pid=$!
		sleep "$delay"
		kill -TERM "$pid" 2>/dev/null
		wait "$pid"
		statuses+=("$?")
	done
	echo "delay $delay s: ${statuses[*]}"
done
}

echo "== timeout"
flock "$built/build.lock" bash -c 'exec sleep 600' &
holder=$!
sleep 0.3
FUZZ_WORK=$built timeout 3 bash "$job" adp 22 60 2>&1
echo "lock wait under timeout 3: status $?"
# flock runs its command as a child that holds the lock too.
pkill -P "$holder"
kill "$holder" 2>/dev/null
wait "$holder" 2>/dev/null
sleep 0.5
echo "left under FUZZ_WORK: $(ps -eo args | grep -F -- "$built/" | grep -cv -e grep)"
FUZZ_WORK=$built timeout 3 bash "$job" adp 22 60 2>&1
echo "libFuzzer under timeout 3: status $?"
sleep 0.5
echo "left under FUZZ_WORK: $(ps -eo args | grep -F -- "$built/" | grep -cv -e grep)"

echo "== other: a second checkout's job on this FUZZ_WORK"
other=$scratch/other-checkout
rm -rf "$other"
mkdir -p "$other"
git -C "$checkout" archive HEAD | tar -x -C "$other"
FUZZ_WORK=$built bash "$other/fuzz/run_job.sh" adp 23 2 2>&1
echo "status $?"

echo "== symlink: the documented manual build from a symlinked checkout path"
link=$scratch/checkout-link
work=$scratch/work-symlink
rm -rf "$work" "$link"
ln -s "$checkout" "$link"
(
	cd "$link" || exit 1
	cmake -S fuzz -B "$work/build" -DCMAKE_C_COMPILER=clang >/dev/null
	grep '^CMAKE_HOME_DIRECTORY' "$work/build/CMakeCache.txt"
	cmake --build "$work/build" -j16 >/dev/null
	FUZZ_WORK=$work fuzz/run_job.sh adp 24 2 2>&1
	echo "run_job.sh through the link after the documented build: status $?"
)

echo "== classify: stand-in libFuzzer"
cwork=$scratch/work-classify
rm -rf "$cwork"
mkdir -p "$cwork"
cmake -S "$checkout/fuzz" -B "$cwork/build" -DCMAKE_C_COMPILER=clang >/dev/null
cmake --build "$cwork/build" -j16 >/dev/null
for kind in crash timeout none ok; do
	cat >"$cwork/build/fuzz_adp" <<EOF
#!/usr/bin/env bash
# Stand-in libFuzzer: write a $kind artifact with the run's prefix, or none.
for arg; do case \$arg in -artifact_prefix=*) prefix=\${arg#-artifact_prefix=} ;; esac; done
case $kind in
crash) : >"\${prefix}crash-0" ; exit 1 ;;
timeout) : >"\${prefix}timeout-0" ; exit 1 ;;
none) exit 1 ;;
ok) exit 0 ;;
esac
EOF
	chmod +x "$cwork/build/fuzz_adp"
	touch -d '+1 hour' "$cwork/build/fuzz_adp"
	FUZZ_WORK=$cwork bash "$job" adp 25 2 2>&1
	echo "stand-in $kind: status $?"
done
