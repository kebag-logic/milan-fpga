#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Reviewer spot check: with the guard in place, a run that writes a finding
# input still exits 1, also when libFuzzer's own status is 1 and standard error
# is closed; with no input, libFuzzer status 1 gives 3.
# Usage: bash probe_standin_finding.sh CHECKOUT WARM_FUZZ_WORK SCRATCH
# WARM_FUZZ_WORK must hold a finished default build; it is copied, not changed.
set -u
co=$1 warm=$2 s=$3
mk() {  # $1 work dir, $2 artifact kind or "none", $3 stand-in status
    rm -rf "$1"; cp -a "$warm" "$1"
    b=$1/build-default/fuzz_mmrp
    cat >"$b" <<STUB
#!/usr/bin/env bash
for a; do case \$a in -artifact_prefix=*) p=\${a#-artifact_prefix=} ;; esac; done
[[ $2 == none ]] || : >"\${p}$2-standin"
exit $3
STUB
    chmod +x "$b"; touch "$b"
}
mk "$s/f1" crash 1; FUZZ_WORK=$s/f1 "$co/fuzz/run_job.sh" mmrp 5 2 2>&-; echo "F1 crash input, status 1, stderr closed: exit $? (expected 1)"
mk "$s/f2" none 1; FUZZ_WORK=$s/f2 "$co/fuzz/run_job.sh" mmrp 5 2 2>/dev/null; echo "F2 no input, status 1: exit $? (expected 3)"
mk "$s/f3" timeout 70; FUZZ_WORK=$s/f3 "$co/fuzz/run_job.sh" mmrp 5 2 2>&-; echo "F3 timeout input, stderr closed: exit $? (expected 4)"
