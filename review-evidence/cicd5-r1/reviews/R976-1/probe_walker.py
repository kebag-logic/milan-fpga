#!/usr/bin/env python3
"""Probe the extended CI walker with extra fixtures, through the differential harness's own functions.

Each fixture is resolved by the walker (ci_differential.walk) and run by the host's
real bash and make (ci_differential.run), exactly as the harness does in the CI image,
but on the host tools, so the result is a reviewer probe and not an image measurement.

Input:  CHECKOUT, a checkout at the reviewed head, and SHFMT, the pinned shfmt that
        ci/image/prepare_parser.py fetched.
Output: one JSON object per fixture on stdout: the walker's refusal, the commands it
        resolved and inspected, the commands the real tools ran, whether the working
        directory's own file of the command's name ran, and the harness outcome.
Exit 0 when every fixture was measured; 2 on a usage error.

Usage:
    python3 -I probe_walker.py CHECKOUT SHFMT > walker-probe.jsonl
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path


def fixtures(shell: object, make: object) -> list[dict]:
    """The probe fixtures: the sensitive-name unset forms, and a canned recipe under a dry run."""
    # A file in the working directory named like the command: it leaves a marker when it is the one that runs.
    local_tool = '#!/bin/sh\necho ran > ran-the-working-directory-file\n'
    return [
        # The reviewed form: `unset PATH` needs an exact, reviewed use.
        shell('probe-unset-path-name', [], 'unset PATH\nzz_probe after\n', expect='refused',
              files={'zz_probe': local_tool}, executable=['zz_probe']),
        # The element form on the same name: bash unsets the whole scalar.
        shell('probe-unset-path-element', [], "unset 'PATH[0]'\nzz_probe after\n", expect='refused',
              files={'zz_probe': local_tool}, executable=['zz_probe']),
        shell('probe-unset-ifs-element', [], "unset 'IFS[0]'\nzz_probe after\n", expect='refused'),
        shell('probe-unset-bash-env-element', [], "unset 'BASH_ENV[0]'\nzz_probe after\n", expect='refused'),
        # A canned recipe whose second line carries `+`: under -n make runs that line only.
        make('probe-dry-run-canned-plus', [],
             'define TWO\nzz_probe printed-only\n+zz_probe forced\nendef\nall:\n\t$(TWO)\n', run='make -n\n'),
    ]


def main() -> int:
    """Measure every probe fixture and print one JSON line each."""
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    checkout, shfmt = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    os.environ['CI_IMAGE_SHFMT'] = str(shfmt)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(checkout / 'scripts'))
    import ci_differential
    from ci_differential_fixtures import make, shell
    for fixture in fixtures(shell, make):
        with tempfile.TemporaryDirectory(prefix='walker-probe-') as scratch:
            tree = Path(scratch) / 'tree'
            tree.mkdir()
            ci_differential.build(fixture, tree)
            walked = ci_differential.walk(fixture, tree)
            ran, statuses = ci_differential.run(fixture, tree, Path(scratch))
            print(json.dumps({'id': fixture['id'], 'run': fixture['run'], 'refusal': walked['refusal'],
                              'resolved': walked['resolved'], 'inspected': walked['inspected'],
                              'real': ran, 'real_statuses': statuses,
                              'working_directory_file_ran': (tree / 'ran-the-working-directory-file').exists(),
                              'outcome': ci_differential.outcome(fixture, walked, ran),
                              'shapes': [s for s in walked['shapes'] if 'unset' in s or 'recipe' in s
                                         or 'option' in s]}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
