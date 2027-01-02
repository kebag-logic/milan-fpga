# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Defects in the entries that an image has and in those that it has not (#1431).

Each row is an arm of mutants.py: its name, the file, the text, what it becomes, the adapter, the check that must
fail, one interface, and the source and sink entries of the image.
"""

#: What the emitted decode asks of an entry, on the write side and on the read side.
_WRITE = {"source": "                   : pub_src_w ? (src_entry < AW2_C'(SOURCES_P)",
          "sink": "&& (pub_sink_w ? (entry < AW2_C'(SINKS_P)",
          "talker": "    bnd_at_w    = off_w >= AW2_C'(MBX_BND_BASE_C)\n"
                    "                  && (rel >> $clog2(MBX_BND_STRIDE_C)) < AW2_C'(MBX_N_IF_C)\n"
                    "                  && entry < AW2_C'(BOUND_PER_IF_C)"}
_READ = {"source": "|| (rd_face_area_w == 2'd1 && entry < AW2_C'(SOURCES_P)",
         "sink": "&& (rd_pub_sink_w ? (entry < AW2_C'(SINKS_P)",
         "talker": "    rd_bnd_at_w    = in_block\n                  && entry < AW2_C'(BOUND_PER_IF_C)"}
_LIMIT = {"SOURCES_P": "MBX_N_PUB_SOURCES_C", "SINKS_P": "MBX_N_PUB_SINKS_C", "BOUND_PER_IF_C": "MBX_N_BOUND_C"}


def _to_the_limit(text: str) -> str:
    """The same question with the contract's limit in place of the image's number."""
    name = next(name for name in _LIMIT if f"({name})" in text)
    return text.replace(f"({name})", f"({_LIMIT[name]})")


_ZERO = "N2 each reads 0 after a write of ones"
_KEPT = "N3 and none of these writes moved a register or a port of an entry the image has"
#: The refusal of a write while a commit waits, and one that also counts a write to a sink the image has not.
_REFUSAL = ("  logic face_refused_w;   //! a write that would move a held value, refused and counted\n"
            "  always_comb begin : face_refusal\n    face_refused_w = 1'b0;")
_REFUSES_MISSING = ("  logic missing_r, face_refused_w;\n"
                    "  always_ff @(posedge clk_i) missing_r <= wr_w && face_area_w == 2'd2 && !face_at_w\n"
                    "    && off_w < AW2_C'(MBX_FACE_BASE_C + MBX_FACE_SINK_BASE_C + 16 * MBX_FACE_SINK_STRIDE_C)\n"
                    "    && off_w >= AW2_C'(MBX_FACE_BASE_C) && off_w[3:2] != 2'd3;\n"
                    "  always_comb begin : face_refusal\n    face_refused_w = fw_busy_r[0] && missing_r;")

#: The refusal of a write with a partial strobe, at any address.
_PARTIAL = "  assign refused_w = host_req_i && host_we_i && (host_be_i != 4'hF);"

ROWS = (
    # the last entry that the image has
    ("top-last-sink-is-a-hole", "KL_mbx.sv", _WRITE["sink"], _WRITE["sink"].replace("(SINKS_P)", "(SINKS_P - 1)"), 0,
     "P1 each interface's registers and each sink's entry read back", 1, (9, 9)),
    ("top-last-talker-is-a-hole", "KL_mbx.sv", _WRITE["talker"],
     _WRITE["talker"].replace("(BOUND_PER_IF_C)", "(BOUND_PER_IF_C - 1)"), 0,
     "Q12 the last entry passes its talker", 1, (2, 2)),
    ("top-sinks-counted-as-sources", "KL_mbx.sv", _WRITE["sink"], _WRITE["sink"].replace("SINKS_P", "SOURCES_P"), 0,
     "P1 each interface's registers and each sink's entry read back", 1, (1, 2)),
    # an entry that the image has not reads another one's word
    *((f"top-missing-{what}-reads-another", "KL_mbx.sv", text, _to_the_limit(text), 0, _ZERO, 1, (2, 2))
      for what, text in _READ.items()),
    # a write to an entry that the image has not lands in another one
    *((f"top-missing-{what}-writes-another", "KL_mbx.sv", text, _to_the_limit(text), 0, _KEPT, 1, (2, 2))
      for what, text in _WRITE.items()),
    ("top-missing-sink-refused-in-a-commit", "KL_mbx.sv", _REFUSAL, _REFUSES_MISSING, 0,
     "N4 while a commit waits a write to a missing entry is not refused", 1, (2, 2)),
    # a partial strobe to a sink that the image has not is let go
    ("top-missing-sink-takes-a-partial-strobe", "KL_mbx.sv", _PARTIAL,
     _PARTIAL.replace(";", "\n    && !(off_w >= AW2_C'(MBX_PUB_BASE_C + MBX_PUB_SINK_BASE_C"
                           " + SINKS_P * MBX_PUB_SINK_STRIDE_C)"
                           "\n         && off_w < AW2_C'(MBX_PUB_BASE_C + MBX_PUB_SINK_BASE_C"
                           " + MBX_N_PUB_SINKS_C * MBX_PUB_SINK_STRIDE_C));"), 0,
     "N5 a write with a partial strobe to a missing entry is refused and counted", 1, (2, 2)),
    # the smallest table: with one sink its entry is not compared, so a missing one is taken for it
    ("top-one-sink-is-not-compared", "KL_mbx.sv", _WRITE["sink"],
     _WRITE["sink"].replace("(SINKS_P)", "(SINKS_P > 1 ? SINKS_P : MBX_N_PUB_SINKS_C)"), 0, _KEPT, 1, (1, 1)),
    # the copier goes round the whole of its index, past the entries that the image has
    ("rx-copier-walks-past-the-last-entry", "KL_mbx_rx.sv",
     "else copy_entry_r <= (32'(copy_entry_r) == BOUND_ENTRIES_C - 1) ? '0 : copy_entry_r + ENTRY_IDX_W_C'(1);",
     "else copy_entry_r <= copy_entry_r + ENTRY_IDX_W_C'(1);", 0,
     "Q24 a talker enabled while its frame waits is compared after one round", 1, (9, 9)),
    # the bench leaves the first missing sink out
    ("bench-first-missing-sink-untried", "suite_entries.hpp", "for (std::uint32_t k = sinks_; k <",
     "for (std::uint32_t k = sinks_ + 1u; k <", 0, "N1 each register of each entry the image has not is tried", 1,
     (2, 2)),
)
