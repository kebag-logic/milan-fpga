#!/usr/bin/env bash
# Scratch (not committed): run lwSRP's documented checks (doc/tester.md,
# doc/tools/README.md) on the branch and record each exit status.
set -uo pipefail
G=$VALIDATION_STORAGE/tsnfuzz/r4/gates/lwsrp
CG=$VALIDATION_STORAGE/opt-a808/cgreen/prefix
export CMAKE_PREFIX_PATH=$CG LD_LIBRARY_PATH=$CG/lib CPATH=$CG/include LIBRARY_PATH=$CG/lib
cd $LANES/tsnfuzz/lwSRP
gate() { local name=$1; shift; "$@" > "$G/$name.log" 2>&1; echo "$name rc=$?" | tee -a "$G/gates.txt"; }
for m in OFF ON; do
  gate configure-milan-$m cmake -S . -B $G/build-$m -DCMAKE_BUILD_TYPE=Debug -DLWSRP_MILAN=$m
  gate build-milan-$m cmake --build $G/build-$m --parallel 16
  gate ctest-milan-$m ctest --test-dir $G/build-$m --output-on-failure
  gate unit-milan-$m $G/build-$m/unit_tests
  gate behave-milan-$m env SHLAN_LIBRARY=$G/build-$m/libshlan.so behave
done
gate behave-dry-run behave --dry-run
gate freestanding python3 tests/check_freestanding.py
gate embedded python3 tests/check_embedded.py --work-dir $G/embedded-scratch
gate doc-sentences python3 doc/tools/check_sentences.py
gate doc-references python3 doc/tools/check_references.py
gate doc-references-selftest python3 doc/tools/check_references.py --self-test
gate doc-links-local python3 doc/tools/check_links.py --local-only
gate doc-graphs python3 doc/tools/render_mermaid.py --output $G/graphs
gate equivalence python3 tests/check_equivalence.py --work-dir $G/equivalence --prefix $CG
