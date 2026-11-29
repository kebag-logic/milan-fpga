#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
#
# Reviewer probe: plant one defect per row of mutations.tsv into a disposable
# export of the reviewed commit, build its fuzz harnesses, and report whether
# the harness for that receive path detects the plant.
#
# Usage: mutation_probe.sh REPO COMMIT MUTATIONS_TSV CORPUS_ROOT OUT_DIR SECONDS JOBS
#   REPO         a clone holding COMMIT (read only: the commit is exported with git archive)
#   CORPUS_ROOT  a directory with one corpus subdirectory per harness (adp, acmp, acmp_adp, maap)
#   OUT_DIR      disposable work directory; one subdirectory per plant
#   SECONDS      fuzz time per plant after the corpus replay finds nothing
#   JOBS         plants processed at once
# A plant is DETECTED when the corpus replay or the timed fuzz run exits
# non-zero; otherwise SURVIVED. Output: one line per plant on stdout and
# OUT_DIR/ID/{build,replay,fuzz}.log.
set -euo pipefail
[[ $# -eq 7 ]] || { echo "usage: $0 REPO COMMIT MUTATIONS_TSV CORPUS_ROOT OUT_DIR SECONDS JOBS" >&2; exit 2; }
repo=$1 commit=$2 table=$3 corpus_root=$4 out=$5 seconds=$6 jobs=$7
mkdir -p "$out"

probe() {
	local id=$1 harness=$2 file=$3 old=$4 new=$5
	local dir=$out/$id
	rm -rf "$dir"
	mkdir -p "$dir/src"
	git -C "$repo" archive "$commit" | tar -x -C "$dir/src"
	# Replace exactly one occurrence; refuse an anchor that is missing or repeated.
	python3 -I - "$dir/src/$file" "$old" "$new" <<'EOF'
import sys
path, old, new = sys.argv[1:]
text = open(path).read()
if text.count(old) != 1:
    sys.exit(f"anchor occurs {text.count(old)} times in {path}")
open(path, "w").write(text.replace(old, new))
EOF
	if ! { cmake -S "$dir/src/fuzz" -B "$dir/build" -DCMAKE_C_COMPILER=clang &&
	       cmake --build "$dir/build" -j2; } >"$dir/build.log" 2>&1; then
		echo "$id $harness BUILD-FAILED"
		return
	fi
	mkdir -p "$dir/corpus" "$dir/artifacts"
	cp "$corpus_root/$harness"/* "$dir/corpus/"
	if ! "$dir/build/fuzz_$harness" -runs=0 -artifact_prefix="$dir/artifacts/" "$dir/corpus" >"$dir/replay.log" 2>&1; then
		echo "$id $harness DETECTED-BY-REPLAY $(grep -m1 -E 'invariant broken|ERROR: ' "$dir/replay.log" || true)"
		return
	fi
	if ! "$dir/build/fuzz_$harness" -seed=7 -max_total_time="$seconds" -timeout=25 \
		-dict="$dir/src/fuzz/avtp_control.dict" -artifact_prefix="$dir/artifacts/" "$dir/corpus" \
		>"$dir/fuzz.log" 2>&1; then
		echo "$id $harness DETECTED-BY-FUZZ $(grep -m1 -E 'invariant broken|ERROR: ' "$dir/fuzz.log" || true)"
		return
	fi
	echo "$id $harness SURVIVED $(grep -m1 -E 'Done [0-9]+ runs' "$dir/fuzz.log" || true)"
}
export -f probe
export repo commit corpus_root out seconds

grep -v '^#' "$table" | while IFS=$'\t' read -r id harness file old new what; do
	printf '%s\0%s\0%s\0%s\0%s\0' "$id" "$harness" "$file" "$old" "$new"
done | xargs -0 -n 5 -P "$jobs" bash -c 'probe "$@"' _ | sort
