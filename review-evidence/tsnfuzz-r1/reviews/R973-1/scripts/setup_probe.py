#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Reviewer probe: make fuzz_acmp_adp.c assert what its setup claims.

Usage: setup_probe.py EXPORTED_TREE
Edits EXPORTED_TREE/fuzz/fuzz_acmp_adp.c (a disposable export of the reviewed
commit, never a checkout) so that, after the four setup BIND_RX commands, it
requires every sink to be bound, to have discovery running and to name
FUZZ_TALKER_ID(sink). Then build the export's fuzz project and replay the
generated acmp_adp seeds with -runs=0: exit 0 means the setup claim holds.
"""
import sys
from pathlib import Path

OLD = """\t\tbind_sink(&a, &fake, sink);
\t}
"""
NEW = """\t\tbind_sink(&a, &fake, sink);
\t}
\tfor (unsigned sink = 0; sink < FUZZ_ACMP_SINKS; ++sink) {
\t\tFUZZ_REQUIRE(a.sinks[sink].bound, "probe: setup bound the sink");
\t\tFUZZ_REQUIRE(a.sinks[sink].disc_running, "probe: setup started discovery");
\t\tFUZZ_REQUIRE(a.sinks[sink].probe_talker == FUZZ_TALKER_ID(sink), "probe: setup names the sink's talker");
\t}
"""


def main():
    path = Path(sys.argv[1]) / "fuzz" / "fuzz_acmp_adp.c"
    text = path.read_text()
    if text.count(OLD) != 1:
        sys.exit(f"{path}: setup loop not found exactly once")
    path.write_text(text.replace(OLD, NEW))
    return 0


if __name__ == "__main__":
    sys.exit(main())
