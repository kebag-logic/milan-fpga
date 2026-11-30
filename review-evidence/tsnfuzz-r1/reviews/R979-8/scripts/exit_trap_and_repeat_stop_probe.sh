#!/usr/bin/env bash
# Two small probes of fuzz/run_job.sh's stop handling.
#
# Usage: exit_trap_and_repeat_stop_probe.sh CHECKOUT SCRATCH
#   CHECKOUT  a tsn-c-stack checkout at the reviewed head (read only)
#   SCRATCH   an empty directory outside the checkout
#
# A. A stand-in script carries the same EXIT trap line as run_job.sh:36 and
#    spins with $? equal to 1. An untrapped SIGTERM, SIGINT or SIGHUP must
#    still end it by that signal, although the trap's `exit 3` runs.
# B. Three SIGTERMs sent back to back to a running job must still give exit 5
#    and leave no libFuzzer process.
# Prints what was observed; exits 0 always: the reader judges.
set -euo pipefail
[[ $# -eq 2 ]] || { echo "usage: $0 CHECKOUT SCRATCH" >&2; exit 2; }
checkout=$(cd "$1" && pwd -P)
scratch=$(mkdir -p "$2" && cd "$2" && pwd -P)

echo "## A. the EXIT trap of run_job.sh:36 when an untrapped signal ends the shell"
grep -n "^trap '((\$? != 1)) || exit 3' EXIT\$" "$checkout/fuzz/run_job.sh" | sed 's/^/run_job.sh line /'
cat >"$scratch/standin.sh" <<'STANDIN'
set -euo pipefail
trap 'seen=$?; echo "trap saw $seen" >&2; ((seen != 1)) || exit 3' EXIT
while :; do ! true; ! true; ! true; ! true; ! true; ! true; ! true; ! true; done
STANDIN
for signal in TERM INT HUP; do
	python3 -I - "$scratch/standin.sh" "$signal" <<'PY'
import signal, subprocess, sys, time
job = subprocess.Popen(["bash", sys.argv[1]], stderr=subprocess.PIPE, text=True,
                       preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
time.sleep(0.3)
job.send_signal(getattr(signal, "SIG" + sys.argv[2]))
_, err = job.communicate()
print(f"SIG{sys.argv[2]}: {err.strip()}; ended by signal {-job.returncode}" if job.returncode < 0
      else f"SIG{sys.argv[2]}: {err.strip()}; exit status {job.returncode}")
PY
done

echo "## B. three SIGTERMs back to back while libFuzzer runs"
work=$scratch/work
FUZZ_WORK=$work "$checkout/fuzz/run_job.sh" adp 4 2 >/dev/null 2>&1 || true
FUZZ_WORK=$work "$checkout/fuzz/run_job.sh" adp 4 120 2>"$scratch/repeat.err" &
job=$!
sleep 4
delivered=0
for _ in 1 2 3; do
	kill -TERM "$job" 2>/dev/null && delivered=$((delivered + 1))
done
echo "signals delivered to a live job: $delivered"
rc=0
wait "$job" || rc=$?
echo "exit $rc; libFuzzer processes left: $(pgrep -f "$work/build/fuzz_adp" -c || true); stderr: $(tr '\n' ' ' <"$scratch/repeat.err" | sed "s#$checkout#CHECKOUT#g; s#$scratch#SCRATCH#g")"
