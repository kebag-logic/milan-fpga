#!/usr/bin/env python3
"""watch_margin.py <sim_main.cpp>: scratch-only patch measuring the #89 Sync receipt watch margin.

Phase 9's adoption starts the 375 ms watch (750000 clocks at the suite's 2 MHz), and a parent refresh
restarts nothing, so phase 10's first pair must arrive inside it. The patch prints the cycle right after
the adopting Announce and at phase 10's start, then the margin left, and stops the run there.
"""
import sys
from pathlib import Path

p = Path(sys.argv[1])
s = p.read_text()
adopt = "    send_announce(10, 100, GMID, 3, PEER_CID, PATH_A, 6000000);\n"
p10 = "  void steer_on_the_first_peer_sync() {\n"
for a in (adopt, p10):
    assert s.count(a) == 1, a
s = s.replace(adopt, adopt + "    watch_from = cyc;\n")
s = s.replace(p10, p10 + """    printf("WATCH adopt %llu phase10 %llu used %llu of 750000 margin %lld clocks\\n",
           (unsigned long long)watch_from, (unsigned long long)cyc,
           (unsigned long long)(cyc - watch_from), 750000ll - (long long)(cyc - watch_from));
    exit(0);
""")
s = s.replace("  uint64_t cyc = 0;\n", "  uint64_t cyc = 0;\n  uint64_t watch_from = 0;\n", 1)
p.write_text(s)
