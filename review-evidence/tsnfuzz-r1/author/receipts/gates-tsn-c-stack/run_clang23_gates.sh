#!/usr/bin/env bash
# Scratch (not committed): the tsn-c-stack gates that lex with the pinned
# clang-18, run with TSN_CLANG=clang (23.1.5) as an indicative substitute,
# once on a checkout. Usage: run_clang23_gates.sh CHECKOUT LABEL
set -uo pipefail
src=$1 label=$2
G=$VALIDATION_STORAGE/tsnfuzz/gates/clang23-$label
GT=$VALIDATION_STORAGE/pbtsn-a866/gtest-1.14
mkdir -p $G/temp; : > $G/gates.txt
export TSN_CLANG=/usr/bin/clang CMAKE_PREFIX_PATH=$GT PKG_CONFIG_PATH=$GT/lib/pkgconfig:$GT/lib64/pkgconfig TMPDIR=$G/temp
cd "$src"
gate() { local name=$1; shift; "$@" > "$G/$name.log" 2>&1; echo "$name rc=$?" | tee -a "$G/gates.txt"; }
gate needles python3 scripts/needle_audit.py --selftest
gate assertion-templates python3 scripts/assertion_templates.py --check --selftest --work $G/assertion-templates
gate dependencies python3 scripts/dependency_selftest.py --work $G/dependency-controls --jobs 16
gate comments python3 scripts/check_comments.py --selftest --work $G/comment-controls
gate conditionals python3 scripts/check_conditionals.py --selftest --work $G/conditionals --jobs 16
gate acmp-cache python3 scripts/check_acmp_cache.py --selftest --work $G/acmp-cache-controls --jobs 16
gate test-inventory python3 scripts/test_inventory.py --build $G/registration --jobs 16
