#!/usr/bin/env bash
# Third probe set for PR #1033, as run one after another by the reviewer.
#   scripts/run_probes3.sh CLONE HEADCOPY BASECOPY OUTDIR SHFMT
# CLONE: the review clone at the head (read only). HEADCOPY, BASECOPY: disposable full copies
# of the clone (cp -a, submodules populated); BASECOPY is checked out at the base here.
set -uo pipefail
CLONE="$1"; HC="$2"; BC="$3"; OUT="$4"; SHFMT="$5"; mkdir -p "$OUT/probes2"
BASE=287bf06fd940cfafd5199f67ca925ea182d9aa63

# F1: the docs workflow's Entity shape gate at the head, at the base, and at the head with
# only ci/image/command-table.json put back to the base's bytes.
(cd "$CLONE" && python3 scripts/check_entity_shape.py --self-test > "$OUT/entity-shape-head.log" 2>&1; echo "rc=$?" >> "$OUT/entity-shape-head.log")
git -C "$BC" checkout -q --detach "$BASE" && git -C "$BC" submodule update -q
(cd "$BC" && python3 scripts/check_entity_shape.py --self-test > "$OUT/entity-shape-base.log" 2>&1; echo "rc=$?" >> "$OUT/entity-shape-base.log")
git -C "$HC" show "$BASE:ci/image/command-table.json" > "$HC/ci/image/command-table.json"
(cd "$HC" && python3 scripts/check_entity_shape.py --self-test > "$OUT/entity-shape-head-with-base-table.log" 2>&1; echo "rc=$?" >> "$OUT/entity-shape-head-with-base-table.log")
git -C "$HC" checkout -q -- ci/image/command-table.json

# F2: the checker with only third_party/lwSRP absent (tsn-c-stack present).
git -C "$HC" submodule deinit -q -f third_party/lwSRP
(cd "$HC" && CI_IMAGE_SHFMT="$SHFMT" python3 scripts/ci_tool_inventory.py --check > "$OUT/probes2/p838-check-without-lwsrp-only.log" 2>&1; echo $? > "$OUT/probes2/p838-check-without-lwsrp-only.rc")
git -C "$HC" submodule update -q --init third_party/lwSRP

# F7: the sim-pool driver with 1-second bounds, then the processes left behind.
sed -e 's/^ARMS_BOUND=1800/ARMS_BOUND=1/' -e 's/^CONTROL_BOUND=300/CONTROL_BOUND=1/' \
  "$HC/scripts/run_sim_pool_tests.sh" > "$HC/scripts/run_sim_pool_tests_bound1.sh"
chmod +x "$HC/scripts/run_sim_pool_tests_bound1.sh"
(cd "$HC" && { scripts/run_sim_pool_tests_bound1.sh; echo "rc=$?"; sleep 3; echo "leftover:";
  pgrep -af 'sim_pool|sim-pool-backpressure|Vmilan_dp' | grep -v pgrep || echo none; } > "$OUT/probes2/p720-bound1.log" 2>&1)
rm -f "$HC/scripts/run_sim_pool_tests_bound1.sh"

# The new docs-gates-4 and docs-gates-0 steps with the submodules those workers have fetched
# when the steps run (no third_party/tsn-c-stack, third_party/lwSRP or external).
git -C "$HC" submodule deinit -q -f third_party/tsn-c-stack third_party/lwSRP
(cd "$HC" && { git submodule status; scripts/run_sim_pool_tests.sh; echo "rc=$?"; } > "$OUT/probes2/p720-hosted-submodules.log" 2>&1)
(cd "$HC" && { python3 sw/mailbox/gen_mailbox.py --check --crosscheck; echo "rc=$?";
  python3 sw/mailbox/gen_mailbox.py --selftest | tail -1; echo "rc=$?";
  python3 sw/firmware/ctrl/test/check_rv32_flags.py; echo "rc=$?";
  python3 sw/firmware/ctrl/test/check_rv32_flags.py --selftest | tail -1; echo "rc=$?"; } > "$OUT/probes2/p922-723-hosted-submodules.log" 2>&1)
git -C "$HC" submodule update -q --init third_party/tsn-c-stack third_party/lwSRP
