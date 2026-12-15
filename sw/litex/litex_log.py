# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Replace runner-specific paths in published LiteX diagnostics."""
from __future__ import annotations

import os
from pathlib import Path
import sys


def _prefixes() -> list[tuple[str, str]]:
    """Replace the longest matching prefix first when the checkout is under the runner home."""
    prefixes = [(Path(__file__).resolve().parents[2], "<checkout>")]
    for variable, token in (("GITHUB_WORKSPACE", "<checkout>"), ("RUNNER_TEMP", "<temp>"), ("HOME", "<home>")):
        if os.environ.get(variable):
            prefixes.append((Path(os.environ[variable]), token))
    return sorted(((str(path), token) for path, token in prefixes if path.is_absolute() and path != path.parent),
                  key=lambda pair: len(pair[0]), reverse=True)


PREFIXES = _prefixes()


def public_log(text: str) -> str:
    """Keep checkout-relative filenames and dependency names in compiler and child errors."""
    for prefix, token in PREFIXES:
        text = text.replace(prefix, token)
    return text


if __name__ == "__main__":
    for line in sys.stdin:
        sys.stdout.write(public_log(line))
