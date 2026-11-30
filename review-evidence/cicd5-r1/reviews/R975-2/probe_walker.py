#!/usr/bin/env python3
"""Reviewer probe: resolve ad-hoc fixtures with the walker and with the host's real bash/make.

Usage: CI_IMAGE_SHFMT=<pinned shfmt> python3 probe_walker.py <checkout> <scratch-dir>
Prints, per fixture, the walker's refusal (if any), what it resolved, and what the real tool ran.
The host tools are not the CI image's (bash 5.2.21 / make 4.3); this falsifies claims, it is not a receipt run.
"""
import json
import sys
import tempfile
from pathlib import Path

checkout, scratch = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(checkout / 'scripts'))
import ci_differential as d  # noqa: E402
from ci_differential_fixtures import shell, make  # noqa: E402

PROBES = [
    shell('probe-unset-indexed-subscript-cmdsub', [],
          "declare -a a=(1 2)\nunset 'a[$(zz_probe hidden-indexed >&2; echo 0)]'\nzz_probe after\n"),
    shell('probe-unset-assoc-subscript-cmdsub', [],
          "declare -A m=([x]=1)\nunset 'm[$(zz_probe hidden-assoc)]' || true\nzz_probe after\n"),
    shell('probe-unset-assoc-declared-subscript-cmdsub', [],
          "declare -A m=()\nm[\"x\"]=1\nunset 'm[$(zz_probe hidden-assoc2)]' || true\nzz_probe after\n"),
    shell('probe-unset-indexed-subscript-variable', [],
          "declare -a a=(1 2)\nk='$(zz_probe hidden-var >&2; echo 0)'\nunset 'a[$k]'\nzz_probe after\n"),
    shell('probe-unset-tree-form-run-litex-sims', [],
          "declare -A asked=()\nasked[\"a\"]=1\nt=a\nunset 'asked[$t]'\nzz_probe after\n"),
    shell('probe-unset-undeclared-subscript-cmdsub', [],
          "unset 'q[$(zz_probe hidden-undeclared; echo 0)]'\nzz_probe after\n"),
    shell('probe-unset-path-at', [], "unset 'PATH[@]'\nzz_probe after\n",
          files={'zz_probe': '#!/bin/sh\necho local\n'}, executable=['zz_probe']),
    make('probe-dry-run-make-in-definition', [],
         'define TWO\nzz_probe printed-only\n+zz_probe forced\nendef\nall:\n\t@$(TWO)\n', run='make -n\n'),
    make('probe-dry-run-plain-definition', [],
         'define TWO\nzz_probe one\nzz_probe two\nendef\nall:\n\t$(TWO)\n', run='make -n\n'),
]

for fixture in PROBES:
    with tempfile.TemporaryDirectory(dir=scratch) as work:
        tree, run_scratch = Path(work) / 'tree', Path(work) / 'run'
        tree.mkdir()
        run_scratch.mkdir()
        d.build(fixture, tree)
        walked = d.walk(fixture, tree)
        ran, statuses = d.run(fixture, tree, run_scratch)
        print(json.dumps({'id': fixture['id'], 'refusal': walked['refusal'],
                          'resolved': walked['resolved'], 'inspected': walked['inspected'],
                          'ran': ran, 'statuses': statuses,
                          'outcome': d.outcome(fixture, walked, ran)}, sort_keys=True))
