#!/usr/bin/env bash
# Scratch (not committed): run tsn-c-stack's validate.py gates one by one,
# with the pinned GoogleTest 1.14.0 prefix, and record each exit status.
set -uo pipefail
G=$VALIDATION_STORAGE/tsnfuzz/r2/gates/tsn
GT=$VALIDATION_STORAGE/pbtsn-a866/gtest-1.14
export CMAKE_PREFIX_PATH=$GT PKG_CONFIG_PATH=$GT/lib/pkgconfig:$GT/lib64/pkgconfig TMPDIR=$G/temp
export ASAN_OPTIONS=detect_leaks=1:halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1
cd $LANES/tsnfuzz/tsn-c-stack
gate() { local name=$1; shift; "$@" > "$G/$name.log" 2>&1; echo "$name rc=$?" | tee -a "$G/gates.txt"; }
gate entity-golden python3 scripts/entity_yaml.py --examples --check
gate entity-controls python3 scripts/entity_selftest.py --work $G/entity-controls
gate boundary python3 scripts/check_boundary.py --selftest --work $G/boundary --jobs 16
gate needles python3 scripts/needle_audit.py --selftest
gate assertion-templates python3 scripts/assertion_templates.py --check --selftest --work $G/assertion-templates
gate dependencies python3 scripts/dependency_selftest.py --work $G/dependency-controls --jobs 16
gate comments python3 scripts/check_comments.py --selftest --work $G/comment-controls
gate conditionals python3 scripts/check_conditionals.py --selftest --work $G/conditionals --jobs 16
gate port-contracts python3 scripts/check_port_contracts.py --selftest
gate acmp-cache python3 scripts/check_acmp_cache.py --selftest --work $G/acmp-cache-controls --jobs 16
gate registration-controls python3 scripts/registration_selftest.py --work $G/registration-controls
gate license python3 scripts/check_license.py --selftest
gate traceability python3 scripts/traceability.py --selftest --build $G/registration --jobs 16
gate test-inventory python3 scripts/test_inventory.py --build $G/registration --jobs 16
gate coverage-controls python3 scripts/coverage_selftest.py
gate privacy-selftest python3 scripts/check_privacy.py --selftest
gate privacy python3 scripts/check_privacy.py
gate gcc-configure cmake -S . -B $G/gcc -DCMAKE_BUILD_TYPE=Debug -DCMAKE_C_COMPILER=gcc -DCMAKE_CXX_COMPILER=g++ -DTSN_COVERAGE=ON
gate gcc-build cmake --build $G/gcc -j16
gate gcc-test ctest --test-dir $G/gcc --output-on-failure -j16
gate coverage python3 scripts/coverage.py $G/gcc
gate clang-sanitizers-configure cmake -S . -B $G/san -DCMAKE_BUILD_TYPE=Debug -DCMAKE_C_COMPILER=clang -DCMAKE_CXX_COMPILER=clang++ -DTSN_SANITIZERS=ON
gate clang-sanitizers-build cmake --build $G/san -j16
gate clang-sanitizers-test ctest --test-dir $G/san --output-on-failure -j16
gate static-analysis python3 scripts/static_analysis.py
gate graphs python3 scripts/render_graphs.py --output $G/graphs
gate baremetal python3 scripts/baremetal.py --work $G/rv32 --jobs 16
