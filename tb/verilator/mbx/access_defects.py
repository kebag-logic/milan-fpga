# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The planted defects of the register access (#1321); mutants.py runs them with its own.

Most act on accesses that come close together, the last three on what a read answers.

Each row has the fields of mutants.Arm, in their order.
"""

from __future__ import annotations

#: The two clocks after an answer. On AXI4-Lite only a write that stood on the bus before the answer has its request
#: there; the suite's single writes wait for the response first. On Wishbone every access comes that early, so these
#: defects are planted for AXI4-Lite only.
_BEHIND = ("  logic [1:0] behind_r;\n"
           "  always_ff @(posedge clk_i) behind_r <= {behind_r[0], host_ack_o};\n")
#: The same two clocks, one later: where a register write asked for in them is done.
_DONE_BEHIND = _BEHIND + ("  logic [1:0] done_behind_r;\n"
                          "  always_ff @(posedge clk_i) done_behind_r <= behind_r;\n")

ROWS = (
    ("axil-write-behind-a-write-lost", "KL_mbx.sv",
     "  assign wr_w      = host_req_i && host_we_i && (host_be_i == 4'hF);\n",
     _BEHIND + "  assign wr_w      = host_req_i && host_we_i && (host_be_i == 4'hF) && !(|behind_r);\n",
     1, "Y2 of two writes in a row to one register the later one stays"),
    ("axil-commit-behind-a-commit-taken", "KL_mbx.sv",
     "  logic face_refused_w;   //! a write that would move a held value, refused and counted\n"
     "  always_comb begin : face_refusal\n"
     "    face_refused_w = 1'b0;\n"
     "    if (fw_busy_r[wr_face_if_r]",
     _DONE_BEHIND + "  logic face_refused_w;   //! a write that would move a held value, refused and counted\n"
     "  always_comb begin : face_refusal\n"
     "    face_refused_w = 1'b0;\n"
     "    if (!(|done_behind_r) && fw_busy_r[wr_face_if_r]",
     1, "Y3 a commit right behind a commit is refused"),
    ("axil-reset-keeps-a-whole-write", "KL_mbx_axil.sv",
     "      aw_full_r <= 1'b0;\n      aw_addr_r <= '0;\n"
     "      w_full_r  <= 1'b0;\n      w_data_r  <= '0;\n      w_strb_r  <= '0;\n",
     "", 1, "Y4 a write cut by a reset in any of its clocks is gone after it"),
    # the bench leaves a pause: a clock without a request behind each Wishbone access
    ("bench-wb-run-pauses", "bench.hpp",
     "            if (!acked) {\n                answers.push_back(kNoAnswer);\n                ++bus_timeouts;\n"
     "            }\n",
     "            if (!acked) {\n                answers.push_back(kNoAnswer);\n                ++bus_timeouts;\n"
     "            }\n            dut_->wb_cyc_i = 0;\n            dut_->wb_stb_i = 0;\n            step();\n",
     0, "Y0 each of these accesses reached the mailbox as early as this adapter allows"),
    # and on AXI4-Lite a write that waits for the response before it
    ("bench-axil-run-waits", "bench.hpp",
     "dut_->s_awvalid_i = a && a->we;",
     "dut_->s_awvalid_i = a && a->we && answers.size() == offered;",
     1, "Y0 each of these accesses reached the mailbox as early as this adapter allows"),
    # the generator gives the last channel two counters exchanged: each select is right, its value is the other's
    ("top-two-counters-of-a-channel-exchanged", "KL_mbx.sv",
     "32'(rate_drop_w[16*4 +: 16]), MBX_RATE_DROP_COUNT_LSB_C, MBX_RATE_DROP_COUNT_WIDTH_C)))\n"
     "                  | ({32{rd_hit_w[112]}} & 32'(mbx_place_f(32'(tx_err_w[16*4 +: 16])",
     "32'(tx_err_w[16*4 +: 16]), MBX_RATE_DROP_COUNT_LSB_C, MBX_RATE_DROP_COUNT_WIDTH_C)))\n"
     "                  | ({32{rd_hit_w[112]}} & 32'(mbx_place_f(32'(rate_drop_w[16*4 +: 16])",
     0, "N0 RATE_DROP of channel 4"),
    ("top-link-reads-down", "KL_mbx.sv", "32'(link_up_w)", "32'('0)", 0, "E3 LINK reads the level of every interface"),
    # an error in the clock of its clear is lost
    ("top-err-clear-wins-over-an-error", "KL_mbx.sv",
     "      else if (wr_hit_r[0] && mbx_field_f(", "      if (wr_hit_r[0] && mbx_field_f(", 0,
     "Y5 ERR set in the clock of its clear or later stays, and set before it is cleared"),
    # the answer register stays as it was at a hole of the publication block
    ("top-pub-hole-keeps-the-answer-before", "KL_mbx.sv", "      if (rd_q_r) rd_group_r <= rd_group_w;",
     "      if (rd_q_r && (|rd_hit_w || rd_off_w < AW2_C'(MBX_PUB_BASE_C)\n"
     "                   || rd_off_w >= AW2_C'(MBX_PUB_BASE_C + MBX_N_IF_C * MBX_PUB_STRIDE_C)))\n"
     "        rd_group_r <= rd_group_w;",
     0, "P4 every hole of every interface block"),
)
