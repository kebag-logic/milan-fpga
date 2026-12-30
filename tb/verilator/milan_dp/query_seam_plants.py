#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""query_seam_plants.py - the seam bench's planted defects, each refused by exactly the checks it names.

Each arm plants one defect into a copy of milan_datapath.sv, or of an answer
face, the change arbiter or the channel maps below it (GET_COUNTERS
KL_counter_query.sv, Milan-info KL_stream_query.sv, GET_AUDIO_MAP
KL_map_query.sv, KL_ctr_change_arb.sv, KL_chan_maps.sv), builds its seam leg (`make build-qseam`;
`build-qseam8` for an arm that only the 8x8 shape can see; `build-qseamgm`
for one that needs the gPTP plane and its grandmaster change) with DP_SRC,
CTRQ_SRC, STQ_SRC, MAPQ_SRC, CTRARB_SRC or CMAPS_SRC pointing at the copy and the object
directory of its own, and runs it. An arm is caught when:

  - the run exits 1, the bench's failure status;
  - the set of checks that print FAIL is exactly the set the arm names: one
    missing means the defect slipped past a check, one extra means the arm's
    footprint drifted and the table no longer says what the plant does;
  - the tally's failure count equals the number of FAIL lines;
  - the window digest differs from the clean build's.

A check is named by its label with the beat number and the got/want values
cut off. Before any arm, the driver refuses a set of made-up runs (one extra
failure, one missing, a tally that disagrees, the wrong exit status, an
unmoved digest), the clean builds must pass, and every check the clean 1x1
and plane-on runs list must be failed by at least one arm. --jobs N runs N
arms at once.

    python3 query_seam_plants.py
    python3 query_seam_plants.py --list
    python3 query_seam_plants.py --only NAME
    python3 query_seam_plants.py --jobs N
"""

from __future__ import annotations

import argparse
import concurrent.futures
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts"))
import mutant_stage  # noqa: E402
#: the files an arm can plant in, by name: the source and the Makefile variable that overrides it
SOURCES = {
    "dp": (HERE.parents[2] / "hdl/milan/milan_datapath.sv", "DP_SRC"),
    "arb": (HERE.parents[2] / "hdl/milan/query/KL_ctr_change_arb.sv", "CTRARB_SRC"),
    "ctrq": (HERE.parents[2] / "hdl/milan/query/KL_counter_query.sv", "CTRQ_SRC"),
    "stq": (HERE.parents[2] / "hdl/milan/query/KL_stream_query.sv", "STQ_SRC"),
    "mapq": (HERE.parents[2] / "hdl/milan/query/KL_map_query.sv", "MAPQ_SRC"),
    "cmaps": (HERE.parents[2] / "hdl/milan/map/KL_chan_maps.sv", "CMAPS_SRC"),
}
DIGEST = re.compile(r"^\[QSEAM\] window digest (0x[0-9a-f]+)", re.MULTILINE)
TALLY = re.compile(r"^checks: (\d+)\s+failures: (\d+)$", re.MULTILINE)
#: a FAIL line's label: the beat number and the got/want values are not part of it
FAIL_LINE = re.compile(r"^FAIL (.*?)(?: \(beat \d+\))?(?:: got 0x[0-9a-f]+, want 0x[0-9a-f]+)?$")
CHECK_LINE = re.compile(r"^CHECK (.*?)(?: \(beat \d+\))?$")
#: leg -> (its make target, its object-directory variable, its binary)
LEGS = {
    "qseam": ("build-qseam", "QSEAM_MDIR", "Vmilan_dp_qseam"),
    "qseam8": ("build-qseam8", "QSEAM8_MDIR", "Vmilan_dp_qseam8"),
    "qseamgm": ("build-qseamgm", "QSEAMGM_MDIR", "Vmilan_dp_qseamgm"),
}
#: the legs whose checks every arm table entry together must cover: the 8x8 runs the
#: 1x1's checks, and the plane-on leg runs the [GM] section alone
COVERAGE_LEGS = ("qseam", "qseamgm")


class Arm(NamedTuple):
    """One planted defect: its anchor as tracked, the planted text, every check it fails, the
    leg that runs it and the file of SOURCES the anchor is in."""
    name: str
    anchor: str
    plant: str
    fails: tuple[str, ...]
    leg: str = "qseam"
    source: str = "dp"


# The checks a plant fails, by window, to keep the table below readable.
CTR_ONCE = "[CTR] a selector asked once is answered on its fixed clock"
CTR_GUARD = "[CTR] held gather: at least three selectors answer differently (vacuity guard)"
CTR_CARRIES = "[CTR] held gather: each beat carries its own selector's answer"
CTR_WAITS = "[CTR] held gather: each beat waits for its own selector"
WALK_GUARD = "[CTR] held word walk: at least three selectors answer differently (vacuity guard)"
WALK_CARRIES = "[CTR] held word walk: each beat carries its own selector's answer"
WALK_WAITS = "[CTR] held word walk: each beat waits for its own selector"
AMAP_ONCE = "[AMAP] a selector asked once is answered on its fixed clock"
AMAP_GUARD = "[AMAP] held gather: at least three selectors answer differently (vacuity guard)"
AMAP_CARRIES = "[AMAP] held gather: each beat carries its own selector's answer"
AMAP_WAITS = "[AMAP] held gather: each beat waits for its own selector"
GSI_ONCE = "[GSI] a selector asked once is answered on its fixed clock"
GSI_GUARD = "[GSI] held gather: at least three selectors answer differently (vacuity guard)"
GSI_CARRIES = "[GSI] held gather: each beat carries its own selector's answer"
GSI_WAITS = "[GSI] held gather: each beat waits for its own selector"
JUDGE_GUARD = "[GSI] judge: the unsupported proposal asked alone gets another verdict (vacuity guard)"
JUDGE_AT_ONCE = "[GSI] judge, proposal moved alone with req held: the beat is taken at once (today's hazard)"
JUDGE_STALE = "[GSI] judge, proposal moved alone with req held: the beat carries the previous verdict (today's hazard)"
EVT_REST = "[EVT] at rest LINK_UP is LINK_DOWN + 1 (Milan v1.2 5.3.6.3)"
AVB_UP = "[AVB] a fresh selector 0 captures the qualified link"
AVB_ALONE = "[AVB] selector 1 asked alone serves the snapshot, not the live link"
AVB_HELD = "[AVB] selector 0 reached with req held captures nothing"
AVB_DOWN = "[AVB] a fresh selector 0 captures the link gone down"
EDIT_BOOT = "[EDIT] the boot map writer releases the edit window"
EDIT_NO_WAIT = "[EDIT] once released, the edit window never waits a requested clock"
#: the store is read through GET_AUDIO_MAP, so an arm that breaks that answer fails these too
CSR_IN_WORDS = "[CSR] input: with no edit the crossbar and the store hold each word as written by hand"
CSR_OUT_WORDS = "[CSR] output: with no edit the crossbar and the store hold each word as written by hand"


def evt(edge: str, *whats: str) -> tuple[str, ...]:
    """The [EVT] checks of one link edge ("down" or "up")."""
    return tuple(f"[EVT] link {edge}: {what}" for what in whats)


EVT_ONE = "one counter-change event names AVB_INTERFACE 0"
EVT_OTHER = "no other descriptor's counters change"
EVT_CLOCK = "the event is on its fixed clock after the edge"
EVT_UP = "LINK_UP moves by one on an up edge only"
EVT_DOWN = "LINK_DOWN moves by one on a down edge only"


def edit(port: str, *whats: str) -> tuple[str, ...]:
    """The [EDIT] checks of one port kind ("output" or "input")."""
    return tuple(f"[EDIT] {port} {what}" for what in whats)


MAP_GUARD = "map: power-on holds the mapping the REMOVE names (vacuity guard)"
RM_OPEN = "remove: phase 0 opens a REMOVE"
RM_LIVE = "remove: the live mapping is accepted"
RM_DUP = "remove: the duplicate record is accepted"
RM_COMMIT = "remove: phase 1 can commit"
RM_WRITE = "remove: the first commit beat writes the live map once"
RM_DUP_WRITE = "remove: the duplicate's commit beat writes nothing"
RM_CHANGE = "remove: phase 2 reports the change"
RM_MAP = "remove: the map reads back without that mapping"
CL_OPEN = "claims: phase 0 opens an ADD on the dynamic port"
CL_FREE = "claims: a free side's first mapping is accepted"
CL_SAME = "claims: the same mapping again is accepted"
CL_OTHER = "claims: the claimed side to another is refused"
CL_DROP = "claims: phase 3 drops the command"
CL_MAP = "claims: the dropped command leaves the map as it was"
PB_OPEN = "put back: phase 0 opens an ADD"
PB_ACCEPT = "put back: the mapping is accepted"
PB_COMMIT = "put back: phase 1 can commit"
PB_ONCE = "put back: a commit beat held for 16 clocks writes once"
PB_FIRST = "put back: that write is on the beat's first clock"
PB_CHANGE = "put back: phase 2 reports the change"
PB_MAP = "put back: the map reads back as at power-on"


#: A refusal or a lost write early in a port's sequence leaves the map other than it should
#: be, and the later commands of that port run on it: these are what the put-back ADD fails.
LATER_ADD = (PB_ONCE, PB_FIRST, PB_CHANGE, PB_MAP)


def gm(what: str, *checks: str) -> tuple[str, ...]:
    """The [GM] checks of one graded gather: what each beat carries, or the clocks each waits."""
    return tuple(f"[GM] {what}: {check}" for check in checks)


GM_CARRIES = "each beat carries its answer"
GM_WAITS = "each beat waits for its own selector"
BOOT_WALK = "from boot GET_AS_PATH walks the station alone"
HELD = "a gather held across the change serves what was captured before it"
FRESH_WALK = "a fresh GET_AS_PATH walks the grandmaster, the peer and the station"
GM_BOOT = "[GM] from boot GET_AVB_INFO serves the station as grandmaster (vacuity guard)"
GM_BOOT_UNCOUNTED = "[GM] from boot GPTP_GM_CHANGED reads 0"
GM_CAPABLE = "[GM] with PTP_INCR written, the peer's Pdelay answers make the port asCapable"
GM_MOVES = "[GM] once the peer announces, the served grandmaster moves within the bound"
GM_ALONE = "[GM] after the change an entry asked alone serves the path the last count captured"
GM_FRESH_GM = "[GM] a fresh GET_AVB_INFO selector 0 captures the new grandmaster"
GM_CHANGED = "[GM] GPTP_GM_CHANGED moves by one"
GM_BOOT_MOVE = "[GM] from boot the served grandmaster moves once, to the station"
GM_BOOT_EVT = "[GM] from boot the one AVB_INTERFACE event is the link's, before the grandmaster is published"
GM_MOVE = "[GM] after the announce the served grandmaster moves once, from the station to the peer's"
GM_AVB_ONCE = "[GM] the GET_AVB_INFO change pulse fires once"
GM_ASP_ONCE = "[GM] the GET_AS_PATH change pulse fires once"
GM_AVB_CLOCK = "[GM] the GET_AVB_INFO change pulse is on the clock the grandmaster moves"
GM_ASP_CLOCK = "[GM] the GET_AS_PATH change pulse is on the clock the grandmaster moves"
GM_EVT = "[GM] one counter-change event names AVB_INTERFACE 0"
GM_EVT_CLOCK = "[GM] the event is on its fixed clock after the grandmaster moves"
GM_STRAY = "[GM] no counter-change event names another AVB_INTERFACE"


def doubled(output: str, net: str, register: str) -> str:
    """A split-placement pulse output that also stays high on the clock after its pulse."""
    return (f"    logic {register};\n"
            f"    always_ff @(posedge axis_clk) {register} <= {net};\n"
            f"    assign {output} = {net} || {register};")


def late(*outputs: str) -> str:
    """Fields of the split placement's o_ctl_evt, each registered once more, so each comes a clock late."""
    regs = "".join(f"    logic [$bits(o_ctl_evt.{o})-1:0] {o}_q_r;\n" for o in outputs)
    nets = {"ctr_chg_valid": "pp_ctr_evt_valid_w", "ctr_chg_type": "pp_ctr_evt_type_w",
            "ctr_chg_index": "pp_ctr_evt_index_w", "avb_chg_p": "gsi_avb_chg_w", "asp_chg_p": "gsi_asp_chg_w"}
    flops = "".join(f"      {o}_q_r <= {nets[o]};\n" for o in outputs)
    assigns = "\n".join(f"    assign o_ctl_evt.{o} = {o}_q_r;" for o in outputs)
    return f"{regs}    always_ff @(posedge axis_clk) begin\n{flops}    end\n{assigns}"


def both(*whats: str) -> tuple[str, ...]:
    """The same [EDIT] checks on both port kinds."""
    return edit("output", *whats) + edit("input", *whats)


#: the stretches of the edit face that the bench moves software's write across
AN_OPEN, REFUSED_OPEN, GIVE_UP, AN_ADD = "an open", "an open that is refused", "a give-up", "an ADD that commits"
EVERY_STRETCH = (AN_OPEN, REFUSED_OPEN, GIVE_UP, AN_ADD)
CSR_ONE_ONLY = "no write reaches only the crossbar or only the store"
CSR_REFUSED = "a write is refused on the clocks of a request or an open transaction, and on no other"
CSR_ADDED = "the ADD's own word is in the crossbar and in the store after every write"


def csr(side: str, what: str, *stretches: str) -> tuple[str, ...]:
    """One [CSR] check of one side, "input" or "output", on each stretch named."""
    return tuple(f"[CSR] {side}, {stretch}: {what}" for stretch in stretches)


def csr_word_past_an_edit(side: str) -> tuple[str, ...]:
    """What fails when the crossbar alone takes software's word while an edit is asked for (#1330)."""
    return csr(side, CSR_ONE_ONLY, *EVERY_STRETCH) + csr(side, CSR_REFUSED, *EVERY_STRETCH)


def add_lost(side: str) -> tuple[str, ...]:
    """What fails when the bench does not see the ADD of the fourth stretch change its place."""
    return csr(side, CSR_ADDED, AN_ADD)


def add_elsewhere(side: str) -> tuple[str, ...]:
    """What fails when that ADD leaves another map than the one written by hand, whatever software's write did."""
    return csr(side, CSR_REFUSED, AN_ADD) + csr(side, CSR_ONE_ONLY, AN_ADD) + add_lost(side)


ARMS: tuple[Arm, ...] = (
    # ---- [CTR] ----
    Arm("the counters window takes a beat without its live match",
        "  assign pp_ctr_wait_w = pp_ctr_req_w && !(ctr_srv2_r && ctr_sel_match_w);",
        "  assign pp_ctr_wait_w = pp_ctr_req_w && !ctr_srv2_r;",
        (CTR_CARRIES, CTR_WAITS, WALK_CARRIES, WALK_WAITS), source="ctrq"),
    Arm("the counters window serves one stage early",
        "      ctr_srv2_r   <= pp_ctr_req_w && ctr_sel_match_w && ctr_srv1_r;",
        "      ctr_srv2_r   <= pp_ctr_req_w && ctr_sel_match_w;",
        (CTR_ONCE, CTR_WAITS, WALK_WAITS), source="ctrq"),
    Arm("the counters live match ignores the word",
        "                      && (ctrq_index_r == pp_ctr_desc_index_w)\n"
        "                      && (ctrq_word_r  == pp_ctr_word_w);",
        "                      && (ctrq_index_r == pp_ctr_desc_index_w);",
        (WALK_CARRIES, WALK_WAITS), source="ctrq"),
    Arm("every counters answer reads zero",
        "  assign pp_ctr_data_w = ctr_data_r;",
        "  assign pp_ctr_data_w = 32'd0;",
        # the link counters are read through the same window
        (CTR_GUARD, WALK_GUARD, EVT_REST) + evt("down", EVT_DOWN) + evt("up", EVT_UP), source="ctrq"),
    # ---- [AMAP] ----
    Arm("the audio-map window takes a beat without its live match",
        "                          && (amr_rs_hold_r || !(amap_srv_r && amap_sel_match_w));",
        "                          && (amr_rs_hold_r || !amap_srv_r);",
        (AMAP_CARRIES, AMAP_WAITS), source="mapq"),
    Arm("the audio-map window serves on the walk's last clock",
        "                          && (amr_rs_hold_r || !(amap_srv_r && amap_sel_match_w));",
        "                          && (amr_rs_hold_r || !(amap_done_r && amap_sel_match_w));",
        # the data register loads on the edge after the walk ends, so every beat is the last one's
        (AMAP_ONCE, AMAP_CARRIES, AMAP_WAITS, CSR_IN_WORDS, CSR_OUT_WORDS) + both(MAP_GUARD), source="mapq"),
    Arm("every audio-map answer reads zero",
        "  assign pp_amap_data_w = amap_data_r;",
        "  assign pp_amap_data_w = 64'd0;",
        # every map then reads back empty
        (AMAP_GUARD, CSR_IN_WORDS, CSR_OUT_WORDS) + both(MAP_GUARD), source="mapq"),
    Arm("the output walk ends after one input page (8x8 only: the 1x1's lengths agree)",
        "                    && (32'(amap_walk_jq_r) == AMAP_OUT_KEYS_C - 1))))",
        "                    && (32'(amap_walk_jq_r) == AMAP_PAGE_C - 1))))",
        (AMAP_ONCE, CSR_OUT_WORDS) + edit("output", MAP_GUARD),
        leg="qseam8", source="mapq"),
    # ---- [GSI] ----
    Arm("the stream-info window takes a beat without its live match",
        "                         && (!(gsi_srv2_r && gsi_sel_match_w)",
        "                         && (!gsi_srv2_r",
        # the snapshot is read through the same window, with req held
        (GSI_CARRIES, GSI_WAITS, AVB_ALONE, AVB_HELD, AVB_DOWN), source="stq"),
    Arm("the stream-info window serves one stage early",
        "      gsi_srv2_r   <= pp_gsi_req_w && gsi_sel_match_w && gsi_srv1_r;",
        "      gsi_srv2_r   <= pp_gsi_req_w && gsi_sel_match_w;",
        (GSI_ONCE, GSI_WAITS), source="stq"),
    Arm("every stream-info answer reads zero",
        "  assign pp_gsi_data_w = gsi_data_r;",
        "  assign pp_gsi_data_w = 64'd0;",
        # a zero beat reads as link up, so only the down capture fails
        (GSI_GUARD, JUDGE_GUARD, AVB_DOWN), source="stq"),
    Arm("every format verdict is the same",
        "          4'd15: gsi_ans_raw_w = sfv_verdict_w;",
        "          4'd15: gsi_ans_raw_w = 64'd3;",
        (JUDGE_GUARD,), source="stq"),
    Arm("the judge waits out a proposal its data register has not judged (the hazard fixed)",
        "                             || (amr_rs_run_w && (pp_gsi_kind_w == 2'd0)",
        "                             || ((amr_rs_run_w || (gsi_data_r != gsi_ans_raw_w))"
        " && (pp_gsi_kind_w == 2'd0)",
        (JUDGE_AT_ONCE, JUDGE_STALE), source="stq"),
    # ---- [EVT] ----
    Arm("the AVB_INTERFACE pending bit is never cleared",
        "      pp_ctr_avb_pend_n = 1'b0;",
        "      pp_ctr_avb_pend_n = pp_ctr_avb_pend_r | ctr_avb_dirty_w;",
        evt("down", EVT_ONE, EVT_CLOCK) + evt("up", EVT_ONE, EVT_CLOCK), source="arb"),
    Arm("the AVB_INTERFACE event names the clock domain",
        "          pp_ctr_evt_type_w  = DESC_AVB_INTERFACE_C;",
        "          pp_ctr_evt_type_w  = DESC_CLOCK_DOMAIN_C;",
        evt("down", EVT_ONE, EVT_OTHER, EVT_CLOCK) + evt("up", EVT_ONE, EVT_OTHER, EVT_CLOCK),
        source="arb"),
    Arm("LINK_UP counts two per up edge",
        "ctr_linkup_r <= ctr_linkup_r + 32'd1;",
        "ctr_linkup_r <= ctr_linkup_r + 32'd2;",
        (EVT_REST,) + evt("up", EVT_UP)),
    Arm("LINK_UP also counts a down edge",
        "      if (ctr_avb_link_edge_w &&  eff_link_w) ctr_linkup_r",
        "      if (ctr_avb_link_edge_w) ctr_linkup_r",
        evt("down", EVT_UP)),
    Arm("LINK_DOWN also counts an up edge",
        "      if (ctr_avb_link_edge_w && !eff_link_w) ctr_linkdn_r",
        "      if (ctr_avb_link_edge_w) ctr_linkdn_r",
        # the reset's up edge makes LINK_DOWN equal LINK_UP, so the word walk loses an answer
        (EVT_REST, WALK_GUARD) + evt("up", EVT_DOWN)),
    Arm("only a falling link raises the AVB_INTERFACE event",
        "  wire ctr_avb_dirty_w = ctr_avb_link_edge_w || pp_gm_id_change_p_w;",
        "  wire ctr_avb_dirty_w = (ctr_avb_link_edge_w && !eff_link_w) || pp_gm_id_change_p_w;",
        evt("up", EVT_ONE, EVT_CLOCK)),
    Arm("LINK_DOWN counts two per down edge",
        "ctr_linkdn_r <= ctr_linkdn_r + 32'd1;",
        "ctr_linkdn_r <= ctr_linkdn_r + 32'd2;",
        evt("down", EVT_DOWN)),
    # ---- [AVB] ----
    Arm("the GET_AVB_INFO snapshot is taken on any selector's rising req",
        "       && (pp_gsi_kind_w == 2'd1) && (pp_gsi_sel_w == 4'd0);",
        "       && (pp_gsi_kind_w == 2'd1);",
        (AVB_ALONE, AVB_HELD), source="stq"),
    Arm("the GET_AVB_INFO snapshot is taken on every clock of selector 0",
        "  wire gsi_avb_capture_w = pp_gsi_req_w && !gsi_req_q_r",
        "  wire gsi_avb_capture_w = pp_gsi_req_w",
        (AVB_HELD,), source="stq"),
    Arm("GET_AVB_INFO serves the live link instead of the snapshot",
        "{3'd0, 1'b1, !gsi_link_snap_r, 1'b1, 1'b1,",
        "{3'd0, 1'b1, !eff_link_w, 1'b1, 1'b1,",
        (AVB_ALONE, AVB_HELD), source="stq"),
    Arm("the GET_AVB_INFO snapshot, once up, stays up",
        "        gsi_link_snap_r   <= eff_link_w;",
        "        gsi_link_snap_r   <= gsi_link_snap_r | eff_link_w;",
        (AVB_DOWN,), source="stq"),
    Arm("the GET_AVB_INFO snapshot never holds the link",
        "        gsi_link_snap_r   <= eff_link_w;",
        "        gsi_link_snap_r   <= 1'b0;",
        (AVB_UP,), source="stq"),
    # ---- [EDIT] ----
    Arm("the edit window never leaves the boot wait",
        "  assign pp_amap_edit_wait_w = amap_boot_busy_w;",
        "  assign pp_amap_edit_wait_w = 1'b1;",
        (EDIT_BOOT, EDIT_NO_WAIT), source="cmaps"),
    Arm("the edit window waits on a record beat",
        "  assign pp_amap_edit_wait_w = amap_boot_busy_w;",
        "  assign pp_amap_edit_wait_w = amap_boot_busy_w\n"
        "      || (pp_amap_edit_req_w && (pp_amap_edit_phase_w == 3'd4));",
        (EDIT_NO_WAIT,), source="cmaps"),
    Arm("phase 0 never opens a command",
        "      3'd0: pp_amap_edit_data_w[0] = amap_edit_dynamic_w;",
        "      3'd0: pp_amap_edit_data_w[0] = 1'b0;",
        both(RM_OPEN, CL_OPEN, PB_OPEN), source="cmaps"),
    Arm("phase 1 never commits",
        "      3'd1: pp_amap_edit_data_w[0] = amap_edit_commit_ok_w;",
        "      3'd1: pp_amap_edit_data_w[0] = 1'b0;",
        both(RM_COMMIT, PB_COMMIT), source="cmaps"),
    Arm("phase 2 reports no change",
        "      3'd2: pp_amap_edit_data_w[0] = amap_edit_context_w",
        "      3'd2: pp_amap_edit_data_w[0] = !amap_edit_context_w",
        both(RM_CHANGE, PB_CHANGE), source="cmaps"),
    Arm("phase 3 refuses to drop the command",
        "      3'd3: pp_amap_edit_data_w[0] = 1'b1;",
        "      3'd3: pp_amap_edit_data_w[0] = 1'b0;",
        both(CL_DROP), source="cmaps"),
    Arm("a commit beat raises no live-write pulse",
        "  assign amap_edit_live_wr_p = axis_resetn && amap_edit_beat_w && !amr_own_r",
        "  assign amap_edit_live_wr_p = 1'b0 && amap_edit_beat_w && !amr_own_r",
        both(RM_WRITE, PB_ONCE, PB_FIRST) + add_lost("input") + add_lost("output"),
        source="cmaps"),
    Arm("the live-write pulse comes one clock late",
        "  assign amap_edit_live_wr_p = axis_resetn && amap_edit_beat_w && !amr_own_r\n"
        "      && (pp_amap_edit_phase_w == 3'd5) && amap_edit_context_w\n"
        "      && (amap_edit_in_change_w || amap_edit_out_change_w);",
        "  logic amap_edit_live_wr_q_r;\n"
        "  wire amap_edit_live_wr_now_w = axis_resetn && amap_edit_beat_w && !amr_own_r\n"
        "      && (pp_amap_edit_phase_w == 3'd5) && amap_edit_context_w\n"
        "      && (amap_edit_in_change_w || amap_edit_out_change_w);\n"
        "  always_ff @(posedge axis_clk) amap_edit_live_wr_q_r <= amap_edit_live_wr_now_w;\n"
        "  assign amap_edit_live_wr_p = amap_edit_live_wr_q_r;",
        both(RM_WRITE, PB_FIRST) + add_lost("input") + add_lost("output"),
        source="cmaps"),
    Arm("a commit beat that changes nothing still pulses",
        "      && (amap_edit_in_change_w || amap_edit_out_change_w);",
        "      && 1'b1;",
        both(RM_DUP_WRITE), source="cmaps"),
    Arm("every held clock is a new beat",
        "        amap_edit_seen_r <= 1'b1;",
        "        amap_edit_seen_r <= 1'b0;",
        # an input beat repeated after its write finds the store equal to the claim
        edit("output", PB_ONCE), source="cmaps"),
    # the output port: its claim is on the stream channel
    Arm("the output walk lists no mapping",
        "      amap_out_hit_w = 1'b1;",
        "      amap_out_hit_w = 1'b0;",
        edit("output", MAP_GUARD) + (CSR_OUT_WORDS,), source="mapq"),
    Arm("an output ADD on a claimed channel ignores the claim",
        "          amap_edit_accept_w = !ostreaming_c\n"
        "                               && (oclaim_c\n"
        "                               ? ((obase_c == amap_edit_out_word_w)",
        "          amap_edit_accept_w = !ostreaming_c\n"
        "                               && (1'b0\n"
        "                               ? ((obase_c == amap_edit_out_word_w)",
        edit("output", CL_OTHER), source="cmaps"),
    Arm("the same output mapping twice in one ADD is refused",
        "                               ? ((obase_c == amap_edit_out_word_w)",
        "                               ? ((obase_c != obase_c)",
        edit("output", CL_SAME), source="cmaps"),
    Arm("an output ADD on a free channel is refused",
        "                               : (!amap_edit_out_owner_v_w",
        "                               : (amap_edit_out_owner_v_w",
        edit("output", CL_FREE, CL_SAME, PB_ACCEPT, *LATER_ADD) + add_elsewhere("output"),
        source="cmaps"),
    Arm("an output REMOVE refuses the live mapping",
        "                               : (amap_edit_out_owner_v_w",
        "                               : (!amap_edit_out_owner_v_w",
        edit("output", RM_LIVE, RM_DUP, RM_WRITE, RM_CHANGE, RM_MAP, CL_FREE, CL_SAME, CL_MAP,
             PB_ONCE, PB_FIRST, PB_CHANGE) + add_lost("output"),
        source="cmaps"),
    Arm("a duplicate output REMOVE record is refused",
        "                               ? ((obase_c == 13'd0)",
        "                               ? ((obase_c != obase_c)",
        edit("output", RM_DUP), source="cmaps"),
    Arm("an output REMOVE's commit keeps the channel owned",
        "              amap_out_owner_v_r[amap_edit_out_key_w]\n"
        "                <= !amap_edit_remove_r;",
        "              amap_out_owner_v_r[amap_edit_out_key_w]\n"
        "                <= 1'b1;",
        edit("output", RM_MAP, RM_DUP_WRITE, CL_FREE, CL_SAME, CL_MAP, PB_ACCEPT, *LATER_ADD) + add_elsewhere("output"),
        source="cmaps"),
    Arm("an output ADD's claim writes the map before the commit",
        "                  <= AMAP_OUT_CLUSTER_W_C'(amap_edit_co_w);",
        "                  <= AMAP_OUT_CLUSTER_W_C'(amap_edit_co_w);\n"
        "                amap_out_owner_v_r[amap_edit_out_key_w] <= !amap_edit_remove_r;\n"
        "                amap_out_cluster_r[amap_edit_out_key_w*AMAP_OUT_CLUSTER_W_C +: AMAP_OUT_CLUSTER_W_C]\n"
        "                  <= AMAP_OUT_CLUSTER_W_C'(amap_edit_co_w);",
        edit("output", CL_MAP, PB_ACCEPT, *LATER_ADD), source="cmaps"),
    Arm("the output commit stores cluster 0 whatever the claim",
        "                                      : amap_edit_oclaim_cluster_r[",
        "                                      : AMAP_OUT_CLUSTER_W_C'(0) & amap_edit_oclaim_cluster_r[",
        edit("output", PB_MAP) + add_elsewhere("output"),
        source="cmaps"),
    # the input port: its claim is on the cluster
    Arm("the input walk lists no mapping",
        "      amap_in_hit_w = 1'b1;",
        "      amap_in_hit_w = 1'b0;",
        edit("input", MAP_GUARD) + (CSR_IN_WORDS,), source="mapq"),
    Arm("an input record ignores the claims before it",
        "        iclaim_c = amap_edit_iclaim_v_r[ikey_c];",
        "        iclaim_c = 1'b0;",
        edit("input", CL_OTHER), source="cmaps"),
    Arm("the same input mapping twice in one ADD is refused",
        "                               ? (ibase_c == amap_edit_in_word_w)\n"
        "                               : (!ibase_c[7]",
        "                               ? (ibase_c != ibase_c)\n"
        "                               : (!ibase_c[7]",
        edit("input", CL_SAME), source="cmaps"),
    Arm("an input ADD on a free cluster is refused",
        "                               : (!ibase_c[7]",
        "                               : (ibase_c[7]",
        edit("input", CL_FREE, CL_SAME, PB_ACCEPT, *LATER_ADD) + add_elsewhere("input"),
        source="cmaps"),
    Arm("an input REMOVE refuses the live mapping",
        "                               : (ibase_c == amap_edit_in_word_w);",
        "                               : (ibase_c != amap_edit_in_word_w);",
        edit("input", RM_LIVE, RM_DUP, RM_WRITE, RM_CHANGE, RM_MAP, CL_FREE, CL_SAME, CL_MAP,
             PB_ONCE, PB_FIRST, PB_CHANGE) + add_lost("input"),
        source="cmaps"),
    Arm("a duplicate input REMOVE record is refused",
        "                               ? ((ibase_c == 8'd0)",
        "                               ? ((ibase_c != ibase_c)",
        edit("input", RM_DUP), source="cmaps"),
    Arm("an input REMOVE's commit keeps the stored mapping",
        "              amap_in_store_r[amap_edit_in_key_w*8 +: 8]\n"
        "                <= amap_edit_iclaim_word_r[amap_edit_in_key_w*8 +: 8];",
        "              amap_in_store_r[amap_edit_in_key_w*8 +: 8]\n"
        "                <= amap_edit_remove_r ? amap_in_store_r[amap_edit_in_key_w*8 +: 8]\n"
        "                                      : amap_edit_iclaim_word_r[amap_edit_in_key_w*8 +: 8];",
        edit("input", RM_MAP, RM_DUP_WRITE, CL_FREE, CL_SAME, CL_MAP, PB_ONCE, PB_FIRST, PB_CHANGE) + add_lost("input"),
        source="cmaps"),
    Arm("an input ADD's claim writes the map before the commit",
        "                amap_edit_iclaim_word_r[amap_edit_in_key_w*8 +: 8]\n"
        "                  <= amap_edit_remove_r ? 8'd0 : amap_edit_in_word_w;",
        "                amap_edit_iclaim_word_r[amap_edit_in_key_w*8 +: 8]\n"
        "                  <= amap_edit_remove_r ? 8'd0 : amap_edit_in_word_w;\n"
        "                amap_in_store_r[amap_edit_in_key_w*8 +: 8]\n"
        "                  <= amap_edit_remove_r ? 8'd0 : amap_edit_in_word_w;",
        edit("input", CL_MAP, PB_ACCEPT, *LATER_ADD, RM_WRITE, RM_CHANGE) + add_lost("input"),
        source="cmaps"),
    Arm("the input commit stores the next stream channel",
        "              amap_in_store_r[amap_edit_in_key_w*8 +: 8]\n"
        "                <= amap_edit_iclaim_word_r[amap_edit_in_key_w*8 +: 8];",
        "              amap_in_store_r[amap_edit_in_key_w*8 +: 8]\n"
        "                <= amap_edit_iclaim_word_r[amap_edit_in_key_w*8 +: 8] ^ 8'h01;",
        # the REMOVE stores a non-zero word too, so its duplicate beat still finds a change
        edit("input", PB_MAP, RM_DUP_WRITE) + add_elsewhere("input"),
        source="cmaps"),
    # ---- [CSR] ----
    Arm("software's write is taken while an edit is asked for",
        "  wire cfg_chmap_take_w = cfg_chmap_wr_en && !pp_amap_edit_req_w && !amap_edit_txn_active_r",
        "  wire cfg_chmap_take_w = cfg_chmap_wr_en && !amap_edit_txn_active_r",
        csr("input", CSR_REFUSED, *EVERY_STRETCH) + csr("output", CSR_REFUSED, *EVERY_STRETCH), source="cmaps"),
    Arm("software's write is taken between the steps of a transaction",
        "  wire cfg_chmap_take_w = cfg_chmap_wr_en && !pp_amap_edit_req_w && !amap_edit_txn_active_r",
        "  wire cfg_chmap_take_w = cfg_chmap_wr_en && !pp_amap_edit_req_w",
        # after a refused open no transaction is open
        csr("input", CSR_REFUSED, AN_OPEN, GIVE_UP, AN_ADD) + csr("output", CSR_REFUSED, AN_OPEN, GIVE_UP, AN_ADD),
        source="cmaps"),
    Arm("software's write is taken on the clock that commits an ADD",
        "  wire cfg_chmap_take_w = cfg_chmap_wr_en && !pp_amap_edit_req_w && !amap_edit_txn_active_r",
        "  wire cfg_commit_w = pp_amap_edit_req_w && (pp_amap_edit_phase_w == 3'd5);\n"
        "  wire cfg_chmap_take_w = cfg_chmap_wr_en\n"
        "      && (cfg_commit_w || (!pp_amap_edit_req_w && !amap_edit_txn_active_r))",
        csr("input", CSR_REFUSED, AN_ADD) + csr("input", CSR_ADDED, AN_ADD)
        + csr("output", CSR_REFUSED, AN_ADD) + csr("output", CSR_ADDED, AN_ADD), source="cmaps"),
    Arm("software's write is refused a clock too late, for as many clocks",
        "  wire cfg_chmap_take_w = cfg_chmap_wr_en && !pp_amap_edit_req_w && !amap_edit_txn_active_r",
        "  logic cfg_edit_q_r;\n"
        "  always_ff @(posedge axis_clk) cfg_edit_q_r <= pp_amap_edit_req_w || amap_edit_txn_active_r;\n"
        "  wire cfg_chmap_take_w = cfg_chmap_wr_en && !cfg_edit_q_r",
        csr("input", CSR_REFUSED, *EVERY_STRETCH) + csr("output", CSR_REFUSED, *EVERY_STRETCH), source="cmaps"),
    Arm("the render crossbar alone takes software's word while an edit is asked for",
        "      if (cfg_chmap_in_w) begin\n",
        "      if (cfg_chmap_wr_en && !cfg_chmap_wr_side && pp_amap_edit_req_w && !amap_edit_txn_active_r) begin\n"
        "        amap_edit_iwr_p_r <= 1'b1;\n"
        "        amap_edit_iwr_addr_r <= ADP_DMAP_IN_RPHYS_C[cfg_chmap_in_key_w][5:0];\n"
        "        amap_edit_iwr_word_r <= cfg_rmap_entry_w;\n"
        "      end\n"
        "      if (cfg_chmap_in_w) begin\n",
        csr_word_past_an_edit("input"), source="cmaps"),
    Arm("the capture crossbar alone takes software's word while an edit is asked for",
        "      if (cfg_chmap_out_w) begin\n",
        "      if (cfg_chmap_wr_en && cfg_chmap_wr_side && pp_amap_edit_req_w && !amap_edit_txn_active_r) begin\n"
        "        amap_edit_owr_p_r <= 1'b1;\n"
        "        amap_edit_owr_slot_r <= cfg_chmap_wr_addr;\n"
        "        amap_edit_owr_word_r <= cfg_cmap_entry_w;\n"
        "      end\n"
        "      if (cfg_chmap_out_w) begin\n",
        csr_word_past_an_edit("output"), source="cmaps"),
    Arm("software's word never reaches the render crossbar",
        "        if (ADP_DMAP_IN_RPHYS_C[cfg_chmap_in_key_w][6]) begin\n          amap_edit_iwr_p_r <= 1'b1;",
        "        if (ADP_DMAP_IN_RPHYS_C[cfg_chmap_in_key_w][6]) begin\n          amap_edit_iwr_p_r <= 1'b0;",
        (CSR_IN_WORDS,), source="cmaps"),
    Arm("software's word never reaches the capture crossbar",
        "      if (cfg_chmap_out_w) begin\n        amap_edit_owr_p_r <= 1'b1;",
        "      if (cfg_chmap_out_w) begin\n        amap_edit_owr_p_r <= 1'b0;",
        (CSR_OUT_WORDS,), source="cmaps"),
    Arm("software's word has another channel in the render crossbar than in the store",
        "          amap_edit_iwr_word_r <= cfg_rmap_entry_w;",
        "          amap_edit_iwr_word_r <= cfg_rmap_entry_w ^ 8'h01;",
        (CSR_IN_WORDS,), source="cmaps"),
    Arm("software's input word has another channel, in the crossbar and in the store",
        "                                  cfg_chmap_wr_data[6:4], cfg_chmap_wr_data[2:0]};",
        "                                  cfg_chmap_wr_data[6:4], cfg_chmap_wr_data[2:0] ^ 3'd1};",
        (CSR_IN_WORDS,), source="cmaps"),
    Arm("software's word has the other half in the capture crossbar",
        "        amap_edit_owr_word_r <= cfg_cmap_entry_w;",
        "        amap_edit_owr_word_r <= cfg_cmap_entry_w ^ 13'h0800;",
        (CSR_OUT_WORDS,), source="cmaps"),
    Arm("software's word has another cluster in the output store",
        "          <= cfg_cmap_cluster_w[AMAP_OUT_CLUSTER_W_C-1:0];",
        "          <= cfg_cmap_cluster_w[AMAP_OUT_CLUSTER_W_C-1:0] ^ AMAP_OUT_CLUSTER_W_C'(1);",
        (CSR_OUT_WORDS,), source="cmaps"),
    # ---- [GM], the plane-on leg ----
    Arm("the gPTP port is never enabled",
        "        .port_enabled_i  (eff_link_w),",
        "        .port_enabled_i  (1'b0),",
        (GM_CAPABLE,), leg="qseamgm"),
    Arm("the GET_AVB_INFO snapshot never takes the grandmaster",
        "        gsi_gm_snap_r     <= cfg_adp_gptp_gm;",
        "        gsi_gm_snap_r     <= 64'd0;",
        (GM_BOOT,), leg="qseamgm", source="stq"),
    Arm("the GET_AVB_INFO snapshot keeps its first grandmaster",
        "        gsi_gm_snap_r     <= cfg_adp_gptp_gm;",
        "        gsi_gm_snap_r     <= (|gsi_gm_snap_r) ? gsi_gm_snap_r : cfg_adp_gptp_gm;",
        (GM_FRESH_GM,), leg="qseamgm", source="stq"),
    Arm("GET_AVB_INFO selector 0 serves the live grandmaster",
        "          4'd0: gsi_ans_raw_w = gsi_gm_snap_r;",
        "          4'd0: gsi_ans_raw_w = cfg_adp_gptp_gm;",
        gm(HELD, GM_CARRIES), leg="qseamgm", source="stq"),
    Arm("the GET_AS_PATH count is never captured",
        "        asp_resp_count_r <= asp_live_count_w;",
        "        asp_resp_count_r <= 4'd0;",
        gm(BOOT_WALK, GM_CARRIES) + gm(HELD, GM_CARRIES) + gm(FRESH_WALK, GM_CARRIES) + (GM_ALONE,),
        leg="qseamgm", source="stq"),
    Arm("the GET_AS_PATH count keeps its first value",
        "        asp_resp_count_r <= asp_live_count_w;",
        "        asp_resp_count_r <= (|asp_resp_count_r) ? asp_resp_count_r : asp_live_count_w;",
        gm(FRESH_WALK, GM_CARRIES), leg="qseamgm", source="stq"),
    Arm("the GET_AS_PATH head is never captured",
        "        asp_resp_head_r  <= asp_live_head_w;",
        "        asp_resp_head_r  <= 64'd0;",
        gm(BOOT_WALK, GM_CARRIES) + gm(HELD, GM_CARRIES) + gm(FRESH_WALK, GM_CARRIES) + (GM_ALONE,),
        leg="qseamgm", source="stq"),
    Arm("the GET_AS_PATH head keeps its first value",
        "        asp_resp_head_r  <= asp_live_head_w;",
        "        asp_resp_head_r  <= (|asp_resp_head_r) ? asp_resp_head_r : asp_live_head_w;",
        gm(FRESH_WALK, GM_CARRIES), leg="qseamgm", source="stq"),
    Arm("the GET_AS_PATH tail is never captured",
        "        asp_resp_path_r  <= asp_live_path_w;",
        "        asp_resp_path_r  <= '0;",
        gm(FRESH_WALK, GM_CARRIES), leg="qseamgm", source="stq"),
    Arm("every GET_AS_PATH entry is the head",
        "      if (gsiq_ord_r == 8'd0) asp_served_entry_w = asp_resp_head_r;",
        "      if (1'b1) asp_served_entry_w = asp_resp_head_r;",
        gm(FRESH_WALK, GM_CARRIES), leg="qseamgm", source="stq"),
    Arm("the stream-info live match ignores the ordinal",
        "                      && (gsiq_sel_r   == pp_gsi_sel_w)\n"
        "                      && (gsiq_ord_r   == pp_gsi_ord_w);",
        "                      && (gsiq_sel_r   == pp_gsi_sel_w);",
        gm(BOOT_WALK, GM_CARRIES, GM_WAITS) + gm(FRESH_WALK, GM_CARRIES, GM_WAITS), leg="qseamgm", source="stq"),
    Arm("the GET_AS_PATH snapshot is taken on every clock of the count",
        "       pp_gsi_req_w && !gsi_req_q_r && (pp_gsi_kind_w == 2'd2)",
        "       pp_gsi_req_w && (pp_gsi_kind_w == 2'd2)",
        # the held gather's second count recaptures, so the entry asked alone serves the new path
        gm(HELD, GM_CARRIES) + (GM_ALONE,), leg="qseamgm", source="stq"),
    Arm("the stream-info live match ignores the kind",
        "  wire gsi_sel_match_w = (gsiq_kind_r  == pp_gsi_kind_w)",
        "  wire gsi_sel_match_w = 1'b1",
        # only the held gather's last move, from the count to GET_AVB_INFO selector 0, is kind alone
        gm(HELD, GM_CARRIES, GM_WAITS), leg="qseamgm", source="stq"),
    Arm("the GET_AS_PATH snapshot is taken on any selector's rising req",
        "(pp_gsi_kind_w == 2'd2)\n"
        "       && (pp_gsi_sel_w == 4'd0);",
        "(pp_gsi_kind_w == 2'd2);",
        (GM_ALONE,), leg="qseamgm", source="stq"),
    Arm("the station's first grandmaster counts as a change",
        "  wire pp_gm_id_edge_w  = (|pp_gm_id_q_r) & (pp_gm_id_q_r  != cfg_adp_gptp_gm);",
        "  wire pp_gm_id_edge_w  = (pp_gm_id_q_r  != cfg_adp_gptp_gm);",
        (GM_BOOT_UNCOUNTED, GM_BOOT_EVT), leg="qseamgm"),
    Arm("the served grandmaster output stays zero",
        "    assign o_ctl_evt.gm_id       = cfg_adp_gptp_gm;",
        "    assign o_ctl_evt.gm_id       = 64'd0;",
        (GM_MOVES,), leg="qseamgm"),
    Arm("the served grandmaster output has a bit flipped",
        "    assign o_ctl_evt.gm_id       = cfg_adp_gptp_gm;",
        "    assign o_ctl_evt.gm_id       = cfg_adp_gptp_gm ^ 64'd1;",
        (GM_BOOT_MOVE, GM_MOVE), leg="qseamgm"),
    Arm("no GET_AVB_INFO change pulse",
        "    assign o_ctl_evt.avb_chg_p     = gsi_avb_chg_w;",
        "    assign o_ctl_evt.avb_chg_p     = 1'b0;",
        (GM_AVB_ONCE, GM_AVB_CLOCK), leg="qseamgm"),
    Arm("the GET_AVB_INFO change pulse lasts two clocks",
        "    assign o_ctl_evt.avb_chg_p     = gsi_avb_chg_w;",
        doubled("o_ctl_evt.avb_chg_p", "gsi_avb_chg_w", "avb_chg_q_r"),
        (GM_AVB_ONCE,), leg="qseamgm"),
    Arm("no GET_AS_PATH change pulse",
        "    assign o_ctl_evt.asp_chg_p     = gsi_asp_chg_w;",
        "    assign o_ctl_evt.asp_chg_p     = 1'b0;",
        (GM_ASP_ONCE, GM_ASP_CLOCK), leg="qseamgm"),
    Arm("the GET_AS_PATH change pulse lasts two clocks",
        "    assign o_ctl_evt.asp_chg_p     = gsi_asp_chg_w;",
        doubled("o_ctl_evt.asp_chg_p", "gsi_asp_chg_w", "asp_chg_q_r"),
        (GM_ASP_ONCE,), leg="qseamgm"),
    Arm("the GET_AS_PATH change pulse comes a clock late",
        "    assign o_ctl_evt.asp_chg_p     = gsi_asp_chg_w;",
        "    logic asp_chg_q_r;\n"
        "    always_ff @(posedge axis_clk) asp_chg_q_r <= gsi_asp_chg_w;\n"
        "    assign o_ctl_evt.asp_chg_p     = asp_chg_q_r;",
        (GM_ASP_CLOCK,), leg="qseamgm"),
    Arm("the AVB_INTERFACE event leaves out the grandmaster term",
        "  wire ctr_avb_dirty_w = ctr_avb_link_edge_w || pp_gm_id_change_p_w;",
        "  wire ctr_avb_dirty_w = ctr_avb_link_edge_w;",
        (GM_EVT, GM_EVT_CLOCK), leg="qseamgm"),
    Arm("the counter-change event comes a clock late",
        "    assign o_ctl_evt.ctr_chg_valid = pp_ctr_evt_valid_w;\n"
        "    assign o_ctl_evt.ctr_chg_type  = pp_ctr_evt_type_w;\n"
        "    assign o_ctl_evt.ctr_chg_index = pp_ctr_evt_index_w;",
        late("ctr_chg_valid", "ctr_chg_type", "ctr_chg_index"),
        (GM_EVT_CLOCK, GM_BOOT_EVT), leg="qseamgm"),
    Arm("both change pulses and the event come a clock late",
        "    assign o_ctl_evt.ctr_chg_valid = pp_ctr_evt_valid_w;\n"
        "    assign o_ctl_evt.ctr_chg_type  = pp_ctr_evt_type_w;\n"
        "    assign o_ctl_evt.ctr_chg_index = pp_ctr_evt_index_w;\n"
        "    assign o_ctl_evt.avb_chg_p     = gsi_avb_chg_w;\n"
        "    assign o_ctl_evt.asp_chg_p     = gsi_asp_chg_w;",
        late("ctr_chg_valid", "ctr_chg_type", "ctr_chg_index", "avb_chg_p", "asp_chg_p"),
        (GM_AVB_CLOCK, GM_ASP_CLOCK, GM_EVT_CLOCK, GM_BOOT_EVT), leg="qseamgm"),
    Arm("the AVB_INTERFACE event names index 1",
        "          pp_ctr_evt_type_w  = DESC_AVB_INTERFACE_C;",
        "          pp_ctr_evt_type_w  = DESC_AVB_INTERFACE_C;\n"
        "          pp_ctr_evt_index_w = 16'd1;",
        (GM_BOOT_EVT, GM_EVT, GM_EVT_CLOCK, GM_STRAY), leg="qseamgm", source="arb"),
    Arm("GPTP_GM_CHANGED counts two per change",
        "      if (pp_gm_id_change_p_w)          ctr_gmchg_r  <= ctr_gmchg_r  + 32'd1;",
        "      if (pp_gm_id_change_p_w)          ctr_gmchg_r  <= ctr_gmchg_r  + 32'd2;",
        (GM_CHANGED,), leg="qseamgm"),
)


def build_and_run(mdir: Path, planted: tuple[str, Path] | None, leg: str = "qseam",
                  *flags: str) -> tuple[int, str]:
    """make the leg into mdir, with the Makefile variable of `planted` pointing at its
    planted copy, then run it with flags: (rc, output)."""
    target, mdir_var, binary = LEGS[leg]
    args = ["make", "-s", "--no-print-directory", "-C", str(HERE), target, f"{mdir_var}={mdir}"]
    if planted is not None:
        args.append(f"{planted[0]}={planted[1]}")
    env = dict(os.environ)
    env["VERILATOR_JOBS"] = "4"
    built = subprocess.run(args, capture_output=True, text=True, env=env)
    if built.returncode:
        return -1, (built.stdout + built.stderr)[-3000:]
    ran = subprocess.run([str(mdir / binary), *flags], capture_output=True, text=True, cwd=HERE)
    return ran.returncode, ran.stdout + ran.stderr


def digest(out: str) -> str | None:
    """Return the first seam window digest in out, if there is one."""
    match = DIGEST.search(out)
    return match.group(1) if match else None


def failed_checks(out: str) -> tuple[set[str], int]:
    """The checks a run failed, by label, and the number of FAIL lines it printed."""
    labels = [m.group(1) for m in map(FAIL_LINE.match, out.splitlines()) if m]
    return set(labels), len(labels)


def listed_checks(out: str) -> set[str]:
    """The checks a --list-checks run ran, by label."""
    return {m.group(1) for m in map(CHECK_LINE.match, out.splitlines()) if m}


def judge(rc: int, out: str, fails: tuple[str, ...], clean_digest: str) -> list[str]:
    """Every way a planted run falls short of being caught exactly as the arm says; [] = caught."""
    problems = []
    if rc != 1:
        problems.append(f"exit status {rc}, want 1")
    failed, lines = failed_checks(out)
    tally = TALLY.search(out)
    if tally is None or int(tally.group(2)) != lines:
        problems.append(f"the tally does not count the {lines} FAIL line(s)")
    if missing := sorted(set(fails) - failed):
        problems.append(f"not failed: {missing}")
    if unexpected := sorted(failed - set(fails)):
        problems.append(f"failed but not named: {unexpected}")
    if digest(out) in (None, clean_digest):
        problems.append("the digest did not move")
    return problems


def listing_problems(rc: int, out: str) -> list[str]:
    """Every way a clean --list-checks run falls short of a passing, complete listing; [] = sound."""
    problems = []
    if rc != 0:
        problems.append(f"exit status {rc}, want 0")
    if digest(out) is None:
        problems.append("no window digest")
    tally = TALLY.search(out)
    if tally is None or int(tally.group(1)) == 0:
        return problems + ["no tally of a nonzero number of checks"]
    if int(tally.group(2)) or failed_checks(out)[1]:
        problems.append("a check failed")
    listed = sum(1 for line in out.splitlines() if CHECK_LINE.match(line))
    if listed != int(tally.group(1)):
        problems.append(f"{listed} CHECK line(s) for a tally of {tally.group(1)} checks")
    return problems


def made_up_run(labels: list[str], failures: int | None = None, rc: int = 1, dig: str = "0x2") -> tuple[int, str]:
    """A seam run's output with these FAIL labels, a tally of `failures` and digest `dig`."""
    lines = [f"FAIL {label}: got 0x1, want 0x0" for label in labels]
    lines.append(f"[QSEAM] window digest {dig} over 9 clocks")
    lines.append(f"checks: 9   failures: {len(labels) if failures is None else failures}")
    return rc, "\n".join(lines) + "\n"


def made_up_listing(listed: int = 9, failed: bool = False, rc: int = 0, tally: bool = True) -> tuple[int, str]:
    """A clean --list-checks run's output: `listed` CHECK lines of a 9-check tally."""
    lines = [f"CHECK [X] check {n}" for n in range(listed)]
    if failed:
        lines.append("FAIL [X] check 0")
    lines.append("[QSEAM] window digest 0x2 over 9 clocks")
    if tally:
        lines.append(f"checks: 9   failures: {int(failed)}")
    return rc, "\n".join(lines) + "\n"


def self_test() -> list[str]:
    """The judge's own negative controls: each made-up run below must be refused, the first passed."""
    named = ("[X] one", "[X] two")
    cases = (
        ("the exact footprint", made_up_run(list(named)), True),
        ("one unnamed failure beside all the named ones", made_up_run([*named, "[X] three"]), False),
        ("one named check missing", made_up_run([named[0]]), False),
        ("a tally that disagrees with the FAIL lines", made_up_run(list(named), failures=3), False),
        ("an exit status other than the bench's failure status", made_up_run(list(named), rc=134), False),
        ("an unmoved digest", made_up_run(list(named), dig="0x1"), False),
    )
    listings = (
        ("a complete passing listing", made_up_listing(), True),
        ("a listing whose run failed a check", made_up_listing(failed=True, rc=1), False),
        ("a listing cut short", made_up_listing(listed=5), False),
        ("a listing whose run died before its tally", made_up_listing(rc=-11, tally=False), False),
    )
    return ([f"FAIL driver: {what} was {'refused' if want else 'accepted'}"
             for what, (rc, out), want in cases if (not judge(rc, out, named, "0x1")) != want]
            + [f"FAIL driver: {what} was {'refused' if want else 'accepted'}"
               for what, (rc, out), want in listings if (not listing_problems(rc, out)) != want])


def run_arm(work: Path, arm: Arm, clean: dict[str, str]) -> tuple[bool, str]:
    """Plant one arm, run its seam leg, and report whether exactly the checks it names refused it."""
    tracked, variable = SOURCES[arm.source]
    text = tracked.read_text()
    if text.count(arm.anchor) != 1:
        return False, f"FAIL {arm.name}: its anchor is not in {tracked.name} once"
    slug = arm.name.replace(" ", "_").replace("'", "").replace(":", "").replace("(", "").replace(")", "")
    copy = work / slug / tracked.name
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_text(text.replace(arm.anchor, arm.plant))
    rc, out = build_and_run(copy.parent / "obj", (variable, copy), arm.leg)
    problems = judge(rc, out, arm.fails, clean[arm.leg])
    if not problems:
        return True, f"ok   {arm.name}: exactly its {len(arm.fails)} check(s) failed, digest moved"
    verdict = f"FAIL {arm.name} ({arm.leg}): " + "; ".join(problems)
    if rc < 0:
        verdict += "\n" + out[-2000:]
    return False, verdict


def uncovered(listed: set[str]) -> list[str]:
    """The checks the clean run ran that no arm names."""
    named = {label for arm in ARMS for label in arm.fails}
    return sorted(listed - named)


def clean_controls(work: Path, legs: set[str]) -> tuple[dict[str, str], dict[str, str], list[str]]:
    """Build and run each leg clean, once, listing its checks: the digests, the listings, and a
    problem for each leg whose run does not pass or does not list every check it tallies."""
    digests, listings, problems = {}, {}, []
    for leg in sorted(legs):
        rc, out = build_and_run(work / f"clean-{leg}", None, leg, "--list-checks")
        if found := listing_problems(rc, out):
            problems.append(f"FAIL control: the tracked datapath must pass {leg}: {'; '.join(found)}\n{out[-2000:]}")
            continue
        digests[leg], listings[leg] = digest(out), out
    return digests, listings, problems


def coverage(listings: dict[str, str]) -> list[str]:
    """A problem for each check a clean coverage leg lists that no arm names."""
    listed = set().union(*(listed_checks(listings[leg]) for leg in COVERAGE_LEGS))
    return [f"FAIL coverage: no arm fails {label!r}" for label in uncovered(listed)]


def main() -> int:
    """Every arm, or --only one, or --list them; the exit status is the verdict."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--only")
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args()
    if args.list:
        print("\n".join(f"{arm.name} [{arm.leg}]" for arm in ARMS))
        return 0
    arms = [arm for arm in ARMS if args.only in (None, arm.name)]
    if not arms:
        print(f"no arm named {args.only!r}")
        return 2
    if driver_problems := self_test():
        print("\n".join(driver_problems))
        return 1
    print("ok   driver: refuses an extra, a missing, a miscounted, a wrong-status and an unmoved run, "
          "and a failed, a short and a dead listing")
    work = Path(mutant_stage.mkdtemp("qseam-plants-", parent=HERE))
    try:
        clean, listings, problems = clean_controls(work, set(COVERAGE_LEGS) | {arm.leg for arm in arms})
        if problems:
            print("\n".join(problems))
            return 1
        print(f"ok   control: the tracked datapath passes {', '.join(sorted(clean))}")
        gaps = coverage(listings)
        print("\n".join(gaps) if gaps else "ok   coverage: every check the bench runs is named by an arm")
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            results = list(pool.map(lambda arm: run_arm(work, arm, clean), arms))
        print("\n".join(verdict for _, verdict in results))
        bad = sum(not caught for caught, _ in results)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f"seam plants: {len(arms) - bad} of {len(arms)} caught by exactly the checks each names; "
          f"{len(gaps)} check(s) without an arm")
    return 1 if bad or gaps else 0


if __name__ == "__main__":
    sys.exit(main())
