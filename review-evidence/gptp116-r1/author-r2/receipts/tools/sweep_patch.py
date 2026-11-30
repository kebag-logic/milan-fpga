#!/usr/bin/env python3
"""sweep_patch.py <sim_main.cpp>: scratch-only patch of the engine harness for the #116 cut-length sweep.

In place of phase 8q, from the same mastership, every cut length 1..89 of the 90-octet better-master
Announce is sent, then the whole Announce, then its degrade, printing one SWEEP line per length:
adopted (the whole one elected), dropped (engine Announce drops it cost), master-again. +sweep=asc
or +sweep=desc picks the order; the run then stops. Without +sweep the harness is unchanged.
At main a held context never clears, so one run shows only the first length that holds it: the
ascending run bounds the lengths below, the descending one the lengths above.
"""
import sys
from pathlib import Path

p = Path(sys.argv[1])
s = p.read_text()
call = "    adopt_after_an_announce_cut_at_its_priority_word();\n"
assert s.count(call) == 1
s = s.replace(call, """    {
      const char *order = Verilated::commandArgsPlusMatch("sweep=");
      if (order[0] != '\\0') {
        sweep_cut_lengths(std::string(order) == "+sweep=desc");
        printf("SWEEP done\\n");
        exit(0);
      }
    }
""" + call)
anchor = "  // ---- 8q: #116"
assert s.count(anchor) == 1
s = s.replace(anchor, """  void sweep_cut_lengths(bool descending) {
    const uint64_t GM_Q = 0x00F9F9FFFE000001ull;
    const size_t whole = announce_frame(70, 1, GM_Q, 0, GM_Q, {GM_Q}).b.size();
    for (size_t k = 1; k < whole; k++) {
      const size_t len = descending ? whole - k : k;
      Frame cut = announce_frame(70, 1, GM_Q, 0, GM_Q, {GM_Q});
      cut.b.resize(len);
      send_frame(cut.b, 9100000);
      run_svc(6000);
      const uint16_t e0 = dut->dbg_ev_drop_o;
      send_announce(71, 1, GM_Q, 0, GM_Q, {GM_Q}, 9100000);
      const bool adopted = dut->pub_gm_id_o == GM_Q;
      const unsigned dropped = static_cast<uint16_t>(dut->dbg_ev_drop_o - e0);
      send_announce(72, 250, GM_Q, 0, GM_Q, {GM_Q}, 9200000);
      const bool back = dut->pub_gm_id_o == OUR_CID;
      printf("SWEEP len %zu of %zu adopted %d dropped %u master-again %d\\n",
             len, whole, adopted, dropped, back);
    }
  }

""" + anchor)
p.write_text(s)
