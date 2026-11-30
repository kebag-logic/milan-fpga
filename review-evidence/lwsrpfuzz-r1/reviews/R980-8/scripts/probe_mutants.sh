#!/usr/bin/env bash
# Reviewer probe: do the harnesses and the job script detect planted faults?
#
# Usage: probe_mutants.sh CHECKOUT ROOT [SECONDS]
#   CHECKOUT  a clean git checkout at the reviewed head (never written to)
#   ROOT      an empty scratch directory outside the checkout
#   SECONDS   run time allowed per mutant, default 120
# Each mutant is one edit to a library source in a disposable export of HEAD
# under ROOT, built in its own FUZZ_WORK and fuzzed by the named harness and
# option set. A detected mutant gives job exit 1 and one input named after
# the run. The mutants run concurrently.
# Output: one result line per mutant on standard output, and the finding line
# of its job log. Exit status: 0 always; the caller reads the lines.
set -uo pipefail
[[ $# -ge 2 && $# -le 3 ]] || { echo "usage: $0 CHECKOUT ROOT [SECONDS]" >&2; exit 2; }
checkout=$(realpath "$1")
root=$(realpath "$2")
seconds=${3:-120}
mkdir -p "$root"

# Replace the one occurrence of the fixed text $2 in file $1 by $3; fail if
# it does not occur exactly once, because the mutant would prove nothing.
replace_once() {
    python3 -I -c '
import sys
path, old, new = sys.argv[1:4]
text = open(path).read()
if text.count(old) != 1:
    sys.exit(1)
open(path, "w").write(text.replace(old, new))
' "$1" "$2" "$3"
}

# mutant ID FILE HARNESS OPTION_SET WHAT OLD NEW: export HEAD, apply the edit,
# run one job on it, and write the result to ROOT/ID/result.txt.
mutant() {
    local id=$1 file=$2 harness=$3 option_set=$4 what=$5 old=$6 new=$7
    local tree=$root/$id/tree work=$root/$id/work
    mkdir -p "$tree" "$work"
    git -C "$checkout" archive HEAD | tar -x -C "$tree"
    if ! replace_once "$tree/$file" "$old" "$new"; then
        echo "$id: the mutation site does not match exactly once; skipped" >"$root/$id/result.txt"
        return
    fi
    local rc=0
    FUZZ_WORK=$work "$tree/fuzz/run_job.sh" "$harness" 1 "$seconds" "$option_set" 2>"$root/$id/stderr.txt" || rc=$?
    local inputs
    inputs=$(find "$work/artifacts" -type f | sed "s#$work/##" | sed -E 's/-[0-9]+-[0-9]+-/-START-PID-/' | tr '\n' ' ')
    local line
    line=$(grep -m1 -E "fuzz invariant broken|ERROR: AddressSanitizer|runtime error|ERROR: LeakSanitizer" \
        "$work/logs/$option_set-$harness-1.log" | sed -E 's/^==[0-9]+==//')
    {
        echo "$id $what ($file), $harness in $option_set: exit $rc; inputs: ${inputs:-none}"
        echo "    log: ${line:-no finding line}"
    } >"$root/$id/result.txt"
}

rx_guard='size_t pdu_len)
{
    if (!app || port_id >= priv_of(app)->n_ports || (priv_of(app)->ports[port_id].in_send || priv_of(app)->ports[port_id].prepared_pdu)) {'
rx_guard_mutated='size_t pdu_len)
{
    if (!app || port_id >= priv_of(app)->n_ports || priv_of(app)->ports[port_id].in_send) {'
destroy_queue='        while (work) {
            struct mrp_map_work *next = work->next;
            shlan_free(work);'
destroy_queue_mutated='        while (work) {
            struct mrp_map_work *next = work->next;'

mutant M1 src/core/mrp_pdu.c mrpdu default "vector length check lets one octet too many through" \
    'if (need > end - off) {' 'if (need > end - off + 1u) {' &
mutant M2 src/core/mrp_pdu.c mrpdu default "no validation pass before delivery" \
    'int r = parse_pass(pdu, len, ops, NULL, NULL, NULL);' 'int r = 0;' &
mutant M3 src/core/mrp_mad.c mvrp default "port holding a refused PDU accepts receive" \
    "$rx_guard" "$rx_guard_mutated" &
mutant M4 src/core/mrp_mad.c msrp default "destroy leaves the propagation queue allocated" \
    "$destroy_queue" "$destroy_queue_mutated" &
mutant M5 src/modules/mvrp.c mvrp end-station "decoder accepts VID 4095" \
    'vid > MVRP_VID_MAX ||' 'vid > MVRP_VID_MAX + 1u ||' &
wait
for id in M1 M2 M3 M4 M5; do
    cat "$root/$id/result.txt" 2>/dev/null || echo "$id: no result"
done
echo "== done"
