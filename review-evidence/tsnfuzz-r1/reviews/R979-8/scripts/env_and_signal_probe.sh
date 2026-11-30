#!/usr/bin/env bash
# Three probes of fuzz/run_job.sh that the stop and exit-status probes do not
# make: a caller's ASAN_OPTIONS, a SIGHUP, and a missing coreutils tool.
#
# Usage: env_and_signal_probe.sh CHECKOUT SCRATCH
#   CHECKOUT  a tsn-c-stack git checkout at the reviewed head (read only)
#   SCRATCH   an empty directory outside the checkout
# Prints what each probe observed; exits 0 always: the reader judges.
set -euo pipefail
[[ $# -eq 2 ]] || { echo "usage: $0 CHECKOUT SCRATCH" >&2; exit 2; }
checkout=$(cd "$1" && pwd -P)
scratch=$(mkdir -p "$2" && cd "$2" && pwd -P)

echo "## A. a leak planted in the ADP harness (the frame copy is never freed)"
tree=$scratch/leak-tree
mkdir -p "$tree"
git -C "$checkout" archive HEAD | tar -x -C "$tree"
python3 -I - "$tree/fuzz/fuzz_adp.c" <<'PY'
import pathlib, sys
path = pathlib.Path(sys.argv[1])
text = path.read_text()
old = "\tadp_rx(a, frame, r->len);\n\tfree(frame);\n"
assert text.count(old) == 1
path.write_text(text.replace(old, "\tadp_rx(a, frame, r->len);\n"))
PY
for options in "" "detect_leaks=0" "abort_on_error=1"; do
	work=$scratch/leak-work-${options:-default}
	rc=0
	if [[ -n $options ]]; then
		ASAN_OPTIONS=$options FUZZ_WORK=$work "$tree/fuzz/run_job.sh" adp 1 15 2>/dev/null || rc=$?
	else
		env -u ASAN_OPTIONS FUZZ_WORK="$work" "$tree/fuzz/run_job.sh" adp 1 15 2>/dev/null || rc=$?
	fi
	kinds=$(ls "$work/artifacts/adp" 2>/dev/null | sed -E 's/^[0-9]+-[0-9]+-[0-9]+-([a-z-]+)-.*/\1/' | sort | uniq -c | tr -s ' \n' ' ')
	echo "caller ASAN_OPTIONS='${options}': exit $rc; artifacts by kind:${kinds:- none}"
done

echo "## B. SIGHUP to the job script while libFuzzer runs"
work=$scratch/hup-work
FUZZ_WORK=$work "$checkout/fuzz/run_job.sh" adp 2 2 >/dev/null 2>&1 || true
rc=0
setsid bash -c 'FUZZ_WORK=$1 "$2/fuzz/run_job.sh" adp 2 20 2>"$3/hup.err" & job=$!; sleep 4; kill -HUP "$job"; rc=0; wait "$job" || rc=$?; echo "job exit $rc; libFuzzer processes of this session still running: $(pgrep -s 0 -c fuzz_adp || true)"; sleep 1' probe "$work" "$checkout" "$scratch" || rc=$?
echo "stderr of the job: $(tr '\n' ' ' <"$scratch/hup.err")"
echo "libFuzzer processes left after the probe ended (they end with their own 20 s limit): $(pgrep -f "$work/build/fuzz_adp" -c || true)"

echo "## C. a coreutils tool (date) missing from PATH after a good setup"
bin=$scratch/bin-without-date
mkdir -p "$bin"
for tool in bash env dirname realpath mkdir flock cmake make clang cmp cp touch sed ld ar ranlib cc nm sh rm cat ls tr sort uniq; do
	target=$(command -v "$tool" || true)
	[[ -z $target ]] || ln -sf "$target" "$bin/$tool"
done
rc=0
PATH=$bin FUZZ_WORK=$work "$checkout/fuzz/run_job.sh" adp 2 2 2>"$scratch/date.err" || rc=$?
echo "exit $rc; stderr: $(tr '\n' ' ' <"$scratch/date.err" | sed "s#$checkout#CHECKOUT#g; s#$scratch#SCRATCH#g")"
