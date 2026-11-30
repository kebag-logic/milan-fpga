#!/usr/bin/env python3
"""zerogap_patch.py <sim_main.cpp>: scratch-only patch (on top of sweep_patch.py) for #116's zero-gap case.

+zerogap, in place of phase 8q, from mastership: for each cut length 66..69 of the better master's
90-octet Announce, the cut copy and then, on the very next clock, the whole Announce; then the whole
Announce again after 6000 clocks. One ZEROGAP line per length: whether the back-to-back whole copy was
adopted, the engine drops it cost, and whether the later copy was adopted. Each length ends with the
master degraded, so the next starts from mastership again.
"""
import sys
from pathlib import Path

p = Path(sys.argv[1])
s = p.read_text()
call = '      const char *order = Verilated::commandArgsPlusMatch("sweep=");\n'
assert s.count(call) == 1
s = s.replace(call, """      if (Verilated::commandArgsPlusMatch("zerogap")[0] != '\\0') {
        zero_gap_after_a_cut();
        printf("ZEROGAP done\\n");
        exit(0);
      }
""" + call)
anchor = "  void sweep_cut_lengths(bool descending) {"
assert s.count(anchor) == 1
s = s.replace(anchor, """  void zero_gap_after_a_cut() {
    const uint64_t GM_Q = 0x00F9F9FFFE000001ull;
    for (size_t len = 66; len <= 69; len++) {
      Frame cut = announce_frame(80, 1, GM_Q, 0, GM_Q, {GM_Q});
      cut.b.resize(len);
      const uint16_t e0 = dut->dbg_ev_drop_o;
      send_frame(cut.b, 9100000);
      send_announce(81, 1, GM_Q, 0, GM_Q, {GM_Q}, 9100000);   // SOF on the next clock
      const bool at_once = dut->pub_gm_id_o == GM_Q;
      const unsigned dropped = static_cast<uint16_t>(dut->dbg_ev_drop_o - e0);
      if (at_once) send_announce(82, 250, GM_Q, 0, GM_Q, {GM_Q}, 9200000);
      send_announce(83, 1, GM_Q, 0, GM_Q, {GM_Q}, 9300000);
      const bool later = dut->pub_gm_id_o == GM_Q;
      send_announce(84, 250, GM_Q, 0, GM_Q, {GM_Q}, 9400000);
      printf("ZEROGAP len %zu back-to-back adopted %d dropped %u later adopted %d master-again %d\\n",
             len, at_once, dropped, later, dut->pub_gm_id_o == OUR_CID);
    }
  }

""" + anchor)
p.write_text(s)
